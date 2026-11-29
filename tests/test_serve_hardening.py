import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("HACKEPS_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from tests.fakes import fake_pp_api, load_snapshot

GRANJA = load_snapshot()["farms"][0]["Granja"]
serve = None


class ServeHardeningTest(unittest.TestCase):
    def setUp(self):
        global serve
        from tools.unoq import serve
        for target, name, val in ((serve, "DB", os.path.join(tempfile.mkdtemp(), "h.db")),
                                  (serve.leds, "thinking", mock.Mock()),
                                  (serve.leds, "finished", mock.Mock())):
            p = mock.patch.object(target, name, val)
            p.start()
            self.addCleanup(p.stop)
        with serve.connect() as con:
            con.executescript(serve.SCHEMA)
        serve._cache.clear()
        self.client = serve.app.app.test_client()

    # task 1
    def test_register_refused_through_tunnel(self):
        with mock.patch.object(serve.app, "register_agent") as reg:
            r = self.client.post("/register", headers={"X-Forwarded-For": "1.2.3.4"})
        self.assertEqual(r.status_code, 403)
        reg.assert_not_called()

    def test_register_refused_from_remote_addr(self):
        with mock.patch.object(serve.app, "register_agent") as reg:
            r = self.client.post("/register", environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        self.assertEqual(r.status_code, 403)
        reg.assert_not_called()

    def test_register_allowed_locally(self):
        with mock.patch.object(serve.app, "register_agent", return_value={"ok": 1}) as reg:
            r = self.client.post("/register")
        self.assertEqual(r.status_code, 200)
        reg.assert_called_once()

    # task 2
    def turn(self, agent, state=None):
        payload = {"user_text": "hola", "selected_agent": agent}
        if state is not None:
            payload["previous_state"] = state
        api = fake_pp_api()
        with mock.patch.object(serve, "_call_llm_json",
                               side_effect=RuntimeError("HTTPSConnectionPool(host='brain.example')")), \
                mock.patch.object(serve, "_pp_brain_api", return_value=api):
            return self.client.post("/agent", json=payload)

    def check_failure(self, agent, state=None):
        r = self.turn(agent, state)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["reply"])
        self.assertNotIn("HTTPS", body["reply"])
        self.assertNotIn("brain.example", body["reply"])
        self.assertFalse(body.get("delete_conversation"))
        with serve.connect() as con:
            err = con.execute("SELECT llm_error FROM turns ORDER BY ts DESC LIMIT 1").fetchone()[0]
        self.assertIn("HTTPSConnectionPool", err)
        return body

    def test_llm_failure_pedido_pienso(self):
        state = {"ModelName": "PedidoPienso", "ModelParms": {"Estado": "PP_CAPTURE", "Pedido": {"Granja": GRANJA}}}
        body = self.check_failure("PedidoPienso", state)
        self.assertIn(GRANJA, str(body["agent_state"]))
        self.assertIn("No te he entendido", body["reply"])

    def test_llm_failure_recordatorios(self):
        state = {"ModelName": "Recordatorios", "ModelParms": {"Estado": "REM_CAPTURE", "Reminder": {"Texto": "x"}}}
        body = self.check_failure("Recordatorios", state)
        self.assertIn("Texto", str(body["agent_state"]))

    # task 3
    def api(self):
        raw = {n: mock.Mock(return_value={"n": n}) for n in serve._CACHED + ("create_pedido",)}
        p = mock.patch.object(serve, "_pp_brain_api", side_effect=lambda: dict(raw))
        p.start()
        self.addCleanup(p.stop)
        return raw, serve.pp_brain_api_with_local_data

    def test_cache_hit_then_expiry(self):
        raw, build = self.api()
        with mock.patch.object(serve.time, "monotonic", return_value=100.0):
            a = build()
            a["get_farm"]("G1"); build()["get_farm"]("G1"); build()["get_farm"]("G2")
            build()["get_farms"](vigente_only=False)
            self.assertEqual(raw["get_farm"].call_count, 2)  # G1 once, G2 once
        with mock.patch.object(serve.time, "monotonic", return_value=100.0 + serve.CACHE_TTL + 1):
            build()["get_farm"]("G1")
        self.assertEqual(raw["get_farm"].call_count, 3)

    def test_cached_value_not_shared_and_errors_not_cached(self):
        raw, build = self.api()
        build()["get_piensos"]()["x"] = 1
        self.assertNotIn("x", build()["get_piensos"]())
        raw["get_farm_silos"].side_effect = [RuntimeError("down"), {"silos": []}]
        with self.assertRaises(RuntimeError):
            build()["get_farm_silos"]("G1")
        self.assertEqual(build()["get_farm_silos"]("G1"), {"silos": []})

    def test_create_never_cached_and_invalidates(self):
        raw, build = self.api()
        api = build()
        api["get_farm"]("G1")
        api["create_pedido"]({}); api["create_pedido"]({})
        self.assertEqual(raw["create_pedido"].call_count, 2)
        api["get_farm"]("G1")
        self.assertEqual(raw["get_farm"].call_count, 2)


if __name__ == "__main__":
    unittest.main()
