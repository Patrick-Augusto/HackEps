import json
import os
import sqlite3
import tempfile
import unittest

os.environ["HACKEPS_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")

from tools.unoq import dashboard, serve  # noqa: E402  (serve creates the turns table)


def add_turn(ts, agent, estado, reply, delete=0, state=None):
    with sqlite3.connect(serve.DB) as con:
        con.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ts, agent, "u", estado, estado, reply, 200, 100, 80, None, delete, json.dumps(state or {})))


class DashboardHistoryTest(unittest.TestCase):
    def test_conversations_split_and_orders_extracted(self):
        creados = {"ModelParms": {"Creados": [{"pedido_id": 30, "kilos_totales": 27000},
                                              {"pedido_id": 31, "kilos_totales": 1000}],
                                  "Pedido": [{"Granja": "0001"}]}}
        add_turn(1000, "PedidoPienso", "PP_CAPTURE", "¿Para qué granja?")
        add_turn(1010, "PedidoPienso", "PP_CREATE", "Pedidos 30, 31 creados", delete=1, state=creados)
        add_turn(1020, "PedidoPienso", "PP_CAPTURE", "nuevo")        # after delete_conversation
        add_turn(1030, "Recordatorios", "REM_CAPTURE", "hora?")      # agent switch
        add_turn(5000, "Recordatorios", "REM_CAPTURE", "otra vez")   # long gap

        convs = dashboard.conversations()
        self.assertEqual([len(c["turns"]) for c in convs], [1, 1, 1, 2])  # newest first
        self.assertEqual(convs[-1]["outcome"], "PP_CREATE")

        orders = dashboard.orders()
        self.assertEqual(len(orders), 1)
        self.assertEqual((orders[0]["ids"], orders[0]["kilos"], orders[0]["granja"]), ("30, 31", 28000, "0001"))

        client = dashboard.dash.test_client()
        for tab in ("resumen", "conversaciones", "pedidos", "granjas", "brain"):
            self.assertEqual(client.get("/?tab=" + tab).status_code, 200, tab)


class GranjeroPageTest(unittest.TestCase):
    """Farmer page on the public URL: renders from the collector's tables, never exposes turns or logs."""

    def test_pages_render_from_snapshot(self):
        with sqlite3.connect(serve.DB) as con:
            from tools.unoq import collector
            con.executescript(collector.SCHEMA)
            con.execute("INSERT INTO farms VALUES ('0001','Los Almendros','LLEIDA','ENGORDE',1)")
            con.execute("INSERT INTO lots VALUES ('0001','03',1420,1,'2026-07-20T00:00:00')")
            con.execute("INSERT INTO silos VALUES ('0001','1',10000)")
            con.executemany("INSERT INTO program VALUES (?,?,?,?,?,?,?,?,?)", [
                ("0001", "1", None, "CL-02", "Starter", 5000, 5250, 10, 10),
                ("0001", "2", None, "CC-21", "Prestarter", 12000, 9100, 10, 10)])
        client = serve.app.app.test_client()
        self.assertEqual(client.get("/").status_code, 302)
        lista = client.get("/granja").get_data(as_text=True)
        self.assertIn("Los Almendros", lista)
        self.assertIn("Etapa 2: Faltan 2.900 kg de CC-21", lista)
        page = client.get("/granja/0001").get_data(as_text=True)
        self.assertIn("Esta etapa ya no admite un pedido de 5.000 kg", page)  # máx 13200 - real 9100 = 4100 < 5000
        self.assertIn("Etapa 1 · CL-02", page)
        self.assertNotIn("user_text", page)
        self.assertEqual(client.get("/granja/9999").status_code, 404)


if __name__ == "__main__":
    unittest.main()
