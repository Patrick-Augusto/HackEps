import os
import sqlite3
import tempfile
import unittest

os.environ["HACKEPS_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")

import insights  # noqa: E402
from tests.test_unoq_dashboard import add_turn  # noqa: E402
from tools.unoq import serve  # noqa: E402


class PedidosRelojTest(unittest.TestCase):
    def tearDown(self):  # la DB de turnos se comparte con test_unoq_dashboard
        with sqlite3.connect(serve.DB) as con:
            con.execute("DELETE FROM turns")

    def test_partial_failure_turn_not_double_counted(self):
        c1 = {"pedido_id": 1000, "kilos_totales": 5000}
        c2 = {"pedido_id": 1001, "kilos_totales": 3000}
        parms = {"Pedido": [{"Granja": "0001"}, {"Granja": "0001"}]}
        add_turn(1.0, "pp", "Confirmar", "Creados: 1000. Faltan 1 pedidos. ¿Lo intento otra vez?", 0,
                 {"ModelParms": dict(parms, Creados=[c1])})
        add_turn(2.0, "pp", "Confirmar", "Pedidos 1000, 1001 creados: 8 t para la granja 0001.", 1,
                 {"ModelParms": dict(parms, Creados=[c1, c2])})
        out = insights.pedidos_reloj(db=serve.DB)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["kilos"], 8000)
        self.assertEqual(out[0]["ids"], "1000, 1001")


if __name__ == "__main__":
    unittest.main()
