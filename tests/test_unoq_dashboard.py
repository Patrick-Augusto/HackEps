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


if __name__ == "__main__":
    unittest.main()
