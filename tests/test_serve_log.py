import os
import sqlite3
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("HACKEPS_DB", os.path.join(tempfile.mkdtemp(), "t.db"))


serve = None


class TurnLogTest(unittest.TestCase):
    def setUp(self):
        # lazy import: serve fixes its DB path on import; don't beat other test modules to it
        global serve
        from tools.unoq import serve
        self.db = os.path.join(tempfile.mkdtemp(), "turns.db")
        with sqlite3.connect(self.db) as con:
            con.executescript(serve.SCHEMA)
        for target, name, val in ((serve, "DB", self.db), (serve.leds, "thinking", mock.Mock()),
                                  (serve.leds, "finished", mock.Mock())):
            p = mock.patch.object(target, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.client = serve.app.app.test_client()
        self.result = {"reply": "ok", "delete_conversation": True,
                       "agent_state": {"ModelParms": {"Estado": "PP_CREATE"}}}

    def post(self):
        with mock.patch.object(serve.app, "handle_agent_request", return_value=self.result):
            return self.client.post("/agent", json={"user_text": "hola", "selected_agent": "PedidoPienso"})

    def test_one_row_logged(self):
        self.assertEqual(self.post().status_code, 200)
        with sqlite3.connect(self.db) as con:
            rows = con.execute("SELECT agent, user_text, estado, reply, status, delete_conversation FROM turns").fetchall()
        self.assertEqual(rows, [("PedidoPienso", "hola", "PP_CREATE", "ok", 200, 1)])

    def test_db_failure_does_not_touch_reply(self):
        with mock.patch.object(serve, "connect", side_effect=sqlite3.OperationalError("locked")):
            r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["reply"], "ok")


if __name__ == "__main__":
    unittest.main()
