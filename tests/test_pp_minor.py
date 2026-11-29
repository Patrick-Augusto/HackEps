import copy
import math
import unittest

from PedidoPienso.pp_matching import norm
from PedidoPienso.pp_rules import parse_kilos
from tests.fakes import fake_pp_api
from tests.test_pedido_pienso import llm, pedido, turn


def _kilos(out):
    return out["agent_state"]["ModelParms"]["Pedido"][0]["Lineas"][0]["LineasPienso"][0]["Kilos"]


class MenosTest(unittest.TestCase):
    def test_no_menos_and_al_menos_are_not_negative(self):
        for frase in ("no menos de 6000 kg", "al menos 6000", "al menos seis mil kilos"):
            out, _ = turn(frase, llm("PP_CAPTURE", pedido("0001", ("CC-31", [(6000, 1)]))))
            self.assertEqual(_kilos(out), "6000", frase)

    def test_menos_cinco_mil_still_clears_kilos(self):
        out, _ = turn("menos cinco mil kilos", llm("PP_CAPTURE", pedido("0001", ("CC-31", [(5000, 1)]))))
        self.assertEqual(_kilos(out), "")
        self.assertIn("mayor que cero", out["reply"])


class WordsToDigitsTest(unittest.TestCase):
    def test_y_only_joins_tens_and_units(self):
        self.assertEqual(norm("silos uno y dos"), "silos 1 y 2")
        self.assertEqual(norm("treinta y cuatro"), "34")
        self.assertEqual(norm("ciento treinta y cuatro"), "134")
        self.assertEqual(norm("dos mil treinta y cuatro"), "2034")
        self.assertEqual(norm("veinte y cinco mil"), "25000")
        self.assertEqual(norm("mil y quinientos"), "1500")


class ParseKilosFiniteTest(unittest.TestCase):
    def test_nan_inf_invalid(self):
        for v in ("nan", "NaN", "inf", "-inf", "infinity", float("nan"), float("inf")):
            self.assertEqual(parse_kilos(v), -1.0, v)


class PreviousStateTest(unittest.TestCase):
    def test_missing_model_parms_with_noise(self):
        for prev in ({"ModelName": "PedidoPienso"}, {"ModelName": "PedidoPienso", "ModelParms": "x"}):
            out, _ = turn("eh", llm("PP_CAPTURE"), prev=prev)
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_WAITING_REQUEST")
            self.assertTrue(out["reply"])

    def test_other_agent_state_ignored(self):
        prev = {"ModelName": "Recordatorios", "ModelParms": {"Estado": "PP_CONFIRM", "Validado": "Si", "Pedido": [{"x": 1}]}}
        out, _ = turn("eh", llm("PP_CAPTURE"), prev=prev)
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"], [])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_WAITING_REQUEST")

    def test_validate_exception_falls_back_without_mutating_prev(self):
        seis = pedido("0001", ("CC-31", [(6000, 1)]))
        confirm, _ = turn("x", llm("PP_CAPTURE", seis))
        prev = confirm["agent_state"]
        snapshot = copy.deepcopy(prev)
        api = fake_pp_api()

        def boom(*a, **kw):
            raise RuntimeError("boom")
        api["get_farms"] = boom
        out, _ = turn("granja 1", llm("PP_CAPTURE", seis), prev=prev, api=api)
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertEqual(prev, snapshot)
        out["agent_state"]["ModelParms"]["Estado"] = "mutado"
        self.assertEqual(prev, snapshot)


class BrainFailureTest(unittest.TestCase):
    def test_info_state_failure_keeps_draft(self):
        seis = pedido("0001", ("CC-31", [(6000, 1)]))
        api = fake_pp_api()

        def boom(*a, **kw):
            raise RuntimeError("500")
        api["get_farm_program"] = boom
        out, _ = turn("que toca", llm("PP_INFO_PROGRAM", seis), api=api)
        parms = out["agent_state"]["ModelParms"]
        self.assertEqual(parms["Estado"], "PP_CAPTURE")
        self.assertEqual(parms["Pedido"][0]["Granja"], "0001")
        self.assertIn("No puedo consultar los datos ahora", out["reply"])

    def test_create_without_pedido_id(self):
        seis = pedido("0001", ("CC-31", [(6000, 1)]))
        confirm, _ = turn("x", llm("PP_CAPTURE", seis))
        api = fake_pp_api()
        api["create_pedido"] = lambda **kw: {"pedido": {}}
        out, _ = turn("sí", llm("PP_CREATE", []), prev=confirm["agent_state"], api=api)
        parms = out["agent_state"]["ModelParms"]
        self.assertNotEqual(parms["Estado"], "PP_DONE")
        self.assertEqual(parms["Estado"], "PP_CONFIRM")
        self.assertNotIn("PedidoId", parms)
        self.assertFalse(out["delete_conversation"])
        self.assertIn("No he podido crear", out["reply"])
