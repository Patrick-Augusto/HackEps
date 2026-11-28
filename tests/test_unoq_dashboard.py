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


class GranjeroBITest(unittest.TestCase):
    """Farmer BI on the public URL: the API crosses the collector's tables, never exposes turns or logs."""

    def test_api_crosses_lot_program_silos(self):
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
        self.assertEqual(client.get("/granja").status_code, 302)  # the app needs the trailing slash
        bi = client.get("/granja/api/bi").get_json()
        g = bi["granjas"][0]
        self.assertEqual((g["granja"], g["animales"], g["etapa"], g["pienso"], g["pendiente"]), ("0001", 1420, 2, "CC-21", 2900))
        self.assertEqual((g["cabe"], g["puede_pedir"]), (4100, False))  # max 13200 - real 9100 = 4100 < 5000
        self.assertEqual([(e["etapa"], e["min"], e["max"]) for e in bi["programa"]], [(1, 4500, 5500), (2, 10800, 13200)])
        self.assertEqual(bi["silos"], [{"granja": "0001", "silo": "1", "capacidad": 10000, "piensos": []}])
        add_turn(2000, "PedidoPienso", "PP_CREATE", "Pedido 77 creado: 5000 kg para la granja 0001.", delete=1,
                 state={"ModelParms": {"Creados": [{"pedido_id": 77, "kilos_totales": 5000}],
                                       "Pedido": [{"Granja": "0001", "Lineas": [{"Pienso": "CC-21"}]}]}})
        body = client.get("/granja/api/bi").get_json()
        self.assertEqual(set(body["pedidos"][0]), {"ts", "fecha", "granja", "ids", "kilos", "piensos"})
        raw = client.get("/granja/api/bi").get_data(as_text=True)
        self.assertNotIn("creado: 5000 kg", raw)  # the agent's reply text never reaches the public URL
        self.assertNotIn("user_text", raw)


if __name__ == "__main__":
    unittest.main()
