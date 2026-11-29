import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("HACKEPS_DB", os.path.join(tempfile.mkdtemp(), "t.db"))


serve = granjero = collector = None
WHITELIST = {"ts", "fecha", "granja", "ids", "kilos", "piensos"}


class BiWhitelistTest(unittest.TestCase):
    def setUp(self):
        # lazy import: serve fixes its DB path on import; don't beat other test modules to it
        global collector, granjero, serve
        from tools.unoq import collector, granjero, serve
        self.db = os.path.join(tempfile.mkdtemp(), "bi.db")
        with sqlite3.connect(self.db) as con:
            con.executescript(collector.SCHEMA)
            con.executescript(serve.SCHEMA)
            con.execute("INSERT INTO farms VALUES ('0001','Los Almendros','LLEIDA','ENGORDE',1)")
            state = {"ModelParms": {"Creados": [{"pedido_id": 77, "kilos_totales": 5000}],
                                    "Pedido": [{"Granja": "0001", "Lineas": [{"Pienso": "CC-21"}]}],
                                    "Secret": "SECRET"}}
            con.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (2000, "PedidoPienso", "SECRET user", "PP_CREATE", "PP_CREATE", "Pedido 77 SECRET",
                         200, 1, 1, None, 1, json.dumps(state)))
        for mod in (granjero, serve):
            p = mock.patch.object(mod, "DB", self.db)
            p.start()
            self.addCleanup(p.stop)
        self.client = serve.app.app.test_client()

    def test_pedidos_only_whitelisted_keys(self):
        r = self.client.get("/granja/api/bi")
        self.assertEqual(r.status_code, 200)
        pedidos = r.get_json()["pedidos"]
        self.assertEqual(len(pedidos), 1)
        for p in pedidos:
            self.assertEqual(set(p), WHITELIST)
        self.assertNotIn("SECRET", r.get_data(as_text=True))

    def test_unbuilt_dist_gives_503(self):
        with mock.patch.object(granjero, "DIST", tempfile.mkdtemp()):
            self.assertEqual(self.client.get("/granja/").status_code, 503)


if __name__ == "__main__":
    unittest.main()
