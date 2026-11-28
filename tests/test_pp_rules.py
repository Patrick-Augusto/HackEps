"""Reglas de pp_rules (dueño: A). Sin red: Brain falso con el snapshot real."""
import unittest
from datetime import datetime

from PedidoPienso.pp_rules import validate_pedido
from tests.fakes import fake_pp_api

AHORA = datetime(2026, 11, 30, 10, 0)


def pedido(granja, lote="", pienso="", kilos="", silo=""):
    lineas = [{"Pienso": pienso, "LineasPienso": [{"Kilos": kilos, "Silo": silo}]}] if pienso else []
    return [{"Granja": granja, "FechaPedido": "", "LoteGranja": lote, "Lineas": lineas, "Observaciones": ""}]


def problema(res):
    return (res["problem"] or {}).get("code") or "OK", (res["problem"] or {}).get("campo")


class LoteAlCambiarDeGranjaTest(unittest.TestCase):
    """R4: al pasar de 0001 (un lote, 03, puesto solo) a 0002 (lotes 02 y 03), hay que preguntar."""

    def check(self, actual, previo):
        return validate_pedido(actual, fake_pp_api(), ahora=AHORA, prev_pedidos=previo)

    def test_lote_arrastrado_pregunta(self):
        res = self.check(pedido("2", lote="03"), pedido("0001", lote="03"))
        self.assertEqual(problema(res), ("CHOICE", "LoteGranja"))
        self.assertFalse(res["ok"])

    def test_granja_anterior_dicha_sin_normalizar(self):
        res = self.check(pedido("2", lote="03"), pedido("1", lote="03"))
        self.assertEqual(problema(res), ("CHOICE", "LoteGranja"))

    def test_misma_granja_conserva_el_lote(self):
        res = self.check(pedido("0002", lote="03"), pedido("0002", lote="03"))
        self.assertNotEqual(problema(res)[1], "LoteGranja")
        self.assertEqual(res["pedido"]["LoteGranja"], "03")

    def test_lote_nuevo_elegido_se_respeta(self):
        res = self.check(pedido("2", lote="02"), pedido("0001", lote="03"))
        self.assertNotEqual(problema(res)[1], "LoteGranja")
        self.assertEqual(res["pedido"]["LoteGranja"], "02")

    def test_granja_de_un_lote_lo_pone_sola(self):
        res = self.check(pedido("1", lote="04"), pedido("0009", lote="04"))
        self.assertNotEqual(problema(res)[1], "LoteGranja")
        self.assertEqual(res["pedido"]["LoteGranja"], "03")

    def test_sin_turno_anterior_igual_que_antes(self):
        res = validate_pedido(pedido("0002", lote="03"), fake_pp_api(), ahora=AHORA)
        self.assertEqual(res["pedido"]["LoteGranja"], "03")


if __name__ == "__main__":
    unittest.main()
