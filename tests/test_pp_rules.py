"""Regla opcional 5 ("pide lo que falta"): el agente propone el pendiente de la etapa sin elegir el silo."""
import copy
import unittest

from PedidoPienso.pp_rules import KILOS_MAX_PEDIDO, validate_pedido
from tests.fakes import fake_pp_api, load_snapshot
from tests.test_pedido_pienso import AHORA, pedido


def check(pedidos, data=None):
    return validate_pedido(pedidos, fake_pp_api(data) if data else fake_pp_api(), ahora=AHORA)


def con_etapa(granja, etapa, **cambios):
    """Snapshot con la fila de la etapa cambiada (Prevista, Real, ...)."""
    data = copy.deepcopy(load_snapshot())
    row = next(r for r in data["program"][granja]["rows"] if str(r["Etapa"]) == str(etapa))
    row.update(cambios)
    return data


def lineas(res):
    return [(l["Pienso"], lp["Kilos"], lp["Silo"]) for l in res["pedido"]["Lineas"] for lp in l["LineasPienso"]]


class PendienteTest(unittest.TestCase):
    def test_proposes_pending_without_silo(self):
        # 0005 El Encinar, etapa 2: faltan 6700 kg de CC-21
        res = check(pedido("el encinar"))
        self.assertEqual((res["problem"]["code"], res["problem"]["campo"]), ("MISSING", "Pienso"))
        self.assertEqual(res["problem"]["text"],
                         "El Encinar (engorde), etapa 2: faltan 6700 kg de CC-21.\n¿En qué silo o silos los pongo?")
        self.assertEqual(res["info"]["sugerencia"], [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "6700", "Silo": ""}]}])

    def test_guide_example_25000_minus_12700(self):
        data = con_etapa("0005", 2, Prevista=25000, Real=12700, Desvio=10, DesvioInf=25)
        res = check(pedido("0005"), data)
        self.assertIn("faltan 12300 kg de CC-21.", res["problem"]["text"])
        self.assertEqual((res["info"]["pendiente"], res["info"]["minimo"]), (12300, 6050))  # 18750 - 12700

    def test_accepted_proposal_asks_only_the_silo(self):
        res = check(pedido("0005", ("CC-21", [(6700, "")])))
        self.assertEqual((res["problem"]["code"], res["problem"]["campo"]), ("MISSING", "Silo"))
        self.assertIn("faltan 6700 kg de CC-21", res["problem"]["text"])

    def test_silo_without_kilos_takes_the_proposal(self):
        res = check(pedido("0005", ("CC-21", [("", "2")])))
        self.assertEqual(lineas(res), [("CC-21", "6700", "2")])
        self.assertTrue(res["ok"])

    def test_two_silos_split_evenly(self):
        res = check(pedido("0005", ("CC-21", [("", "1 y 3")])))
        self.assertEqual(lineas(res), [("CC-21", "3350", "1"), ("CC-21", "3350", "3")])

    def test_total_with_two_silos_split_within_capacity(self):
        data = con_etapa("0005", 2, Prevista=40000, Real=12700, Desvio=10, DesvioInf=25)
        # 20000 en silos 1 (8000) y 4 (14000): el pequeño se llena, el resto va al grande
        res = check(pedido("0005", ("CC-21", [(20000, "1"), ("", "4")])), data)
        self.assertEqual(lineas(res), [("CC-21", "8000", "1"), ("CC-21", "12000", "4")])

    def test_does_not_fit_in_said_silos(self):
        res = check(pedido("0005", ("CC-21", [(6700, "1, 1")])))  # repetido: un solo silo de 8000
        self.assertTrue(res["ok"])
        res = check(pedido("0009", ("CC-41", [(30000, "1 y 2")])))
        self.assertEqual(res["problem"]["code"], "SILO_OVER_CAPACITY")
        self.assertIn("En el silo 1 y 2 caben 21000 kg", res["problem"]["text"])

    def test_more_than_27000_says_several_orders(self):
        res = check(pedido("0009"))  # etapa 3 llena: propone 34000 kg de CC-41
        self.assertIn("irá en 2 pedidos", res["problem"]["text"])
        ok = check(pedido("0009", ("CC-41", [("", "4 y 5 y 6")])))
        self.assertTrue(ok["ok"], ok["problem"])
        self.assertEqual(len(ok["pedidos"]), 2)
        for parte in ok["pedidos"]:
            self.assertLessEqual(sum(float(lp["Kilos"]) for l in parte["Lineas"] for lp in l["LineasPienso"]),
                                 KILOS_MAX_PEDIDO)

    def test_kilos_per_silo_unchanged(self):
        res = check(pedido("0005", ("CC-21", [(3000, "1"), (3700, "2")])))
        self.assertEqual(lineas(res), [("CC-21", "3000", "1"), ("CC-21", "3700", "2")])


if __name__ == "__main__":
    unittest.main()
