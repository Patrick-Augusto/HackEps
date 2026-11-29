"""POST /watch/preorden (docs/SDD_PREVISION.md §8): BOOT x2 on the pre-order alarm confirms, PWR rejects. No network."""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("HACKEPS_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

import insights
from tests.fakes import fake_pp_api
from tools.unoq.collector import SCHEMA

LINEAS = [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000", "Silo": "1"}]}]
TOKEN = "s3cret-token"
serve = None


class WatchPreordenTest(unittest.TestCase):
    def setUp(self):
        global serve
        from tools.unoq import serve
        self.db = os.path.join(tempfile.mkdtemp(), "w.db")
        self.brain = fake_pp_api()
        self.leds = mock.Mock()
        for p in (mock.patch.object(serve, "DB", self.db), mock.patch.object(serve.leds, "finished", self.leds),
                  mock.patch.object(serve, "_pp_brain_api", return_value=self.brain),
                  mock.patch.dict(os.environ, {"HACKEPS_WATCH_TOKEN": TOKEN})):
            p.start()
            self.addCleanup(p.stop)
        with sqlite3.connect(self.db) as con:
            con.executescript(SCHEMA)
            con.executescript(serve.SCHEMA)
        con.close()
        serve._cache.clear()
        self.client = serve.app.app.test_client()
        self.pid = self.preorden(LINEAS, "r1")

    def preorden(self, lineas, rid, estado="pendiente", granja="0001"):
        with sqlite3.connect(self.db) as con:
            pid = con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, dias_hasta_vacio, fecha_entrega, estado) "
                              "VALUES (1, ?, ?, 5000, 1.8, '20261130', ?)", (granja, json.dumps(lineas), estado)).lastrowid
            con.execute("INSERT INTO alerta VALUES (?, ?, 1, ?, ?)", ("d%s" % pid, granja, rid, pid))
        con.close()
        return pid

    def post(self, accion, rid="r1", token=TOKEN):
        headers = {} if token is None else {"X-Preorden-Token": token}
        return self.client.post("/watch/preorden", json={"reminder_id": rid, "accion": accion}, headers=headers)

    def estado(self, pid=None):
        with sqlite3.connect(self.db) as con:
            row = con.execute("SELECT estado, pedido_id FROM preorden WHERE id = ?", (pid or self.pid,)).fetchone()
        con.close()
        return row

    def test_token_required_fail_closed(self):
        for token in (None, "wrong", ""):
            self.assertEqual(self.post("confirmar", token=token).status_code, 403)
        with mock.patch.dict(os.environ, {"HACKEPS_WATCH_TOKEN": ""}):
            r = self.post("confirmar")
        self.assertEqual(r.status_code, 403)
        self.assertNotIn(TOKEN, r.get_data(as_text=True))
        self.assertEqual(self.brain["created"], [])
        self.assertEqual(self.estado(), ("pendiente", None))

    def test_confirmar_creates_one_order_and_is_idempotent(self):
        r = self.post("confirmar")
        self.assertEqual(r.status_code, 200, r.get_json())
        (creado,) = self.brain["created"]
        self.assertEqual(r.get_json(), {"ok": True, "mensaje": "Pedido %s creado: 5000 kg CC-21" % creado["pedido_id"]})
        self.assertEqual(creado["lineas"], [{"pienso": "CC-21", "kilos": 5000, "silo": "1"}])
        create_call = next(c for c in self.brain["calls"] if c[0] == "create_pedido")
        self.assertEqual(create_call[2]["metadata"], {"source": "watch-boot", "preorden": self.pid})
        self.assertEqual(self.estado(), ("aceptada", str(creado["pedido_id"])))
        self.leds.assert_called_once_with(200, "PP_CREATE", True, None)
        # the turn row: watch-order history / BI / I9 see it like a voice order
        (p,) = insights.pedidos_reloj("0001", self.db)
        self.assertEqual((p["ids"], p["kilos"], p["piensos"]), (str(creado["pedido_id"]), 5000.0, ["CC-21"]))
        self.assertTrue(p["entregas"][0]["fecha_entrega"])
        with sqlite3.connect(self.db) as con:
            t = con.execute("SELECT agent, user_text, estado, delete_conversation FROM turns").fetchall()
        con.close()
        self.assertEqual(t, [("PedidoPienso", "[BOOT] confirmar pre-orden", "PP_CREATE", 1)])
        r2 = self.post("confirmar")
        self.assertEqual(r2.get_json(), r.get_json())
        self.assertEqual(len(self.brain["created"]), 1)

    def test_rechazar(self):
        r = self.post("rechazar")
        self.assertEqual((r.status_code, r.get_json()), (200, {"ok": True, "mensaje": "Pedido descartado"}))
        self.assertEqual(self.estado(), ("descartada", None))
        self.assertEqual(self.post("confirmar").status_code, 409)  # rejected stays rejected
        self.assertEqual(self.brain["created"], [])

    def test_unknown_and_not_pending(self):
        self.assertEqual(self.post("confirmar", rid="nope").status_code, 404)
        self.assertEqual(self.client.post("/watch/preorden", json={"reminder_id": "r1", "accion": "x"},
                                          headers={"X-Preorden-Token": TOKEN}).status_code, 400)
        pid = self.preorden(LINEAS, "r2", estado="caducada")
        r = self.post("confirmar", rid="r2")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["mensaje"])
        self.assertEqual(self.post("rechazar", rid="r2").status_code, 409)
        self.assertEqual(self.estado(pid), ("caducada", None))
        self.assertEqual(self.brain["created"], [])

    def test_validation_failure_caducada(self):
        pid = self.preorden([{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "1000", "Silo": "1"}]}], "r3")
        r = self.post("confirmar", rid="r3")
        self.assertEqual(r.status_code, 409)
        self.assertIn("5000", r.get_json()["mensaje"])  # the rule message (minimum order)
        self.assertEqual(self.estado(pid), ("caducada", None))
        self.assertEqual(self.brain["created"], [])

    def test_brain_failure_502_without_details(self):
        for fail in (("get_farms",), ("create_pedido",)):
            self.brain = fake_pp_api(fail=fail)
            serve._cache.clear()
            with mock.patch.object(serve, "_pp_brain_api", return_value=self.brain), \
                    self.assertLogs(serve.app.logger, "ERROR"):
                r = self.post("confirmar")
            self.assertEqual(r.status_code, 502)
            self.assertEqual(r.get_json(), {"ok": False, "mensaje": "No se pudo confirmar. Inténtalo por voz."})
            self.assertEqual(self.estado(), ("pendiente", None))  # retry later stays possible


if __name__ == "__main__":
    unittest.main()
