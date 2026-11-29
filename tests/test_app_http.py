import os
import tempfile
import unittest
from unittest import mock

import app as appmod


class AgentRouteTest(unittest.TestCase):
    def setUp(self):
        # serve.py registers hooks on app.app on import; Flask forbids that after the first request
        from tools.unoq import serve  # noqa: F401
        self.client = appmod.app.test_client()

    def test_handler_raises_gives_500(self):
        with mock.patch.object(appmod, "handle_agent_request", side_effect=RuntimeError("boom")):
            r = self.client.post("/agent", json={"user_text": "x", "selected_agent": "PedidoPienso"})
        self.assertEqual(r.status_code, 500)
        self.assertIn("Error interno del agente", r.get_json()["reply"])

    def test_empty_reply_gives_fallback(self):
        with mock.patch.object(appmod, "handle_agent_request", return_value={"reply": "  "}):
            r = self.client.post("/agent", json={"user_text": "x", "selected_agent": "Foo"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["reply"], "El agente no devolvio respuesta valida.")

    def test_non_json_body_is_handled(self):
        r = self.client.post("/agent", data="not json", content_type="text/plain")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["reply"], "No he recibido texto del usuario.")

    def test_health(self):
        r = self.client.get("/health")
        body = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertIs(body["ok"], True)
        self.assertEqual(set(body["implemented_agents"]), {"PedidoPienso", "Recordatorios"})


class RoutingTest(unittest.TestCase):
    def test_empty_user_text(self):
        for p in ({}, {"selected_agent": "PedidoPienso"}, {"user_text": "   ", "selected_agent": "PedidoPienso"}):
            self.assertEqual(appmod.handle_agent_request(p), {"reply": "No he recibido texto del usuario."})

    def test_empty_selected_agent(self):
        for p in ({"user_text": "hola"}, {"user_text": "hola", "selected_agent": " "}):
            self.assertEqual(appmod.handle_agent_request(p), {"reply": "No he recibido selected_agent desde brain."})

    def test_known_agents_routed(self):
        sp, sr = object(), object()
        with mock.patch.object(appmod, "handle_pedido_pienso", return_value=sp) as pp, \
                mock.patch.object(appmod, "handle_recordatorios", return_value=sr) as rec:
            self.assertIs(appmod.handle_agent_request({"user_text": "a", "selected_agent": "PedidoPienso"}), sp)
            self.assertIs(appmod.handle_agent_request({"user_text": "a", "selected_agent": "Recordatorios"}), sr)
        pp.assert_called_once()
        rec.assert_called_once()

    def test_unknown_agent(self):
        r = appmod.handle_agent_request({"user_text": "a", "selected_agent": "Foo"})
        self.assertIs(r["delete_conversation"], True)
        self.assertEqual(r["agent_state"]["ModelName"], "Foo")
        self.assertIn("no esta implementado", r["reply"])


class RunLlmAgentTest(unittest.TestCase):
    def test_empty_text_skips_llm(self):
        agent = mock.Mock(userMessageText="", prevState={"k": 1})
        with mock.patch.object(appmod, "call_llm_json") as llm:
            r = appmod.run_llm_agent(agent, "P")
        llm.assert_not_called()
        self.assertEqual(r["agent_state"], {"k": 1})
        self.assertIs(r["delete_conversation"], False)

    def test_prompt_has_datetime_prefix(self):
        agent = mock.Mock(userMessageText="hola", prevState={})
        with mock.patch.object(appmod, "call_llm_json", return_value={}) as llm:
            appmod.run_llm_agent(agent, "MI PROMPT")
        prompt = llm.call_args.kwargs["prompt_text"]
        self.assertTrue(prompt.startswith("Fecha y hora actual:"))
        self.assertTrue(prompt.endswith("MI PROMPT"))
        agent.set_llm_response.assert_called_once_with({})
        agent.build_result.assert_called_once()


if __name__ == "__main__":
    unittest.main()
