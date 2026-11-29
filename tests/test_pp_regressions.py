import copy
import unittest

from tests.fakes import fake_pp_api, load_snapshot
from tests.test_pedido_pienso import llm, pedido, turn


class ConfirmAmendmentTest(unittest.TestCase):
    def setUp(self):
        self.seis = pedido("0001", ("CC-31", [(6000, 1)]))
        self.confirm, _ = turn("x", llm("PP_CAPTURE", self.seis))
        self.prev = self.confirm["agent_state"]

    def test_yes_with_amended_order_does_not_create_old_one(self):
        siete = pedido("0001", ("CC-31", [(7000, 1)]))
        out, api = turn("sí, pon siete mil en el silo 1", llm("PP_CREATE", siete), prev=self.prev)
        self.assertEqual(api["created"], [])
        parms = out["agent_state"]["ModelParms"]
        self.assertEqual(parms["Estado"], "PP_CONFIRM")
        self.assertEqual(parms["Pedido"][0]["Lineas"][0]["LineasPienso"][0]["Kilos"], "7000")
        self.assertIn("7000", out["reply"])
        self.assertFalse(out["delete_conversation"])

    def test_plain_yes_creates(self):
        out, api = turn("sí", llm("PP_CREATE", []), prev=self.prev)
        self.assertEqual(len(api["created"]), 1)

    def test_yes_with_identical_order_creates(self):
        out, api = turn("sí, adelante", llm("PP_CREATE", copy.deepcopy(self.seis)), prev=self.prev)
        self.assertEqual(len(api["created"]), 1)


class PartialFailureCreadosTest(unittest.TestCase):
    def test_creados_survive_reask_and_no_duplicates(self):
        data = load_snapshot()
        for s in data["silos"]["0006"]:
            s["Capacidad"] = 40000
        dos = pedido("0006", ("CM-40", [(30000, 5), (30000, 6)]))  # trozos validos por si solos (regla opcional 2)
        confirm, _ = turn("x", llm("PP_CAPTURE", dos), api=fake_pp_api(data))
        n = len(confirm["agent_state"]["ModelParms"]["Pedido"])
        self.assertGreater(n, 1)

        api = fake_pp_api(data)
        real, llamadas = api["create_pedido"], []

        def falla_2(*a, **kw):
            llamadas.append(1)
            if len(llamadas) == 2:
                raise RuntimeError("500")
            return real(*a, **kw)
        api["create_pedido"] = falla_2
        out, _ = turn("sí", llm("PP_CREATE", dos), prev=confirm["agent_state"], api=api)
        self.assertEqual(len(api["created"]), 1)

        out, _ = turn("espera que miro", llm("PP_CONFIRM", []), prev=out["agent_state"], api=fake_pp_api(data))
        self.assertEqual(len(out["agent_state"]["ModelParms"]["Creados"]), 1)

        out, api2 = turn("sí", llm("PP_CREATE", dos), prev=out["agent_state"], api=fake_pp_api(data))
        self.assertEqual(len(api2["created"]), n - 1)
        self.assertEqual(len(out["agent_state"]["ModelParms"]["Creados"]), n)

    def test_no_drops_creados(self):
        prev = {"ModelName": "PedidoPienso", "ModelParms": {
            "Pedido": pedido("0001", ("CC-31", [(6000, 1)])), "Estado": "PP_CONFIRM", "Validado": "Si",
            "Creados": [{"pedido_id": 1, "kilos_totales": 1.0}]}}
        out, _ = turn("no", llm("PP_CAPTURE", []), prev=prev)
        self.assertNotIn("Creados", out["agent_state"]["ModelParms"])


if __name__ == "__main__":
    unittest.main()
