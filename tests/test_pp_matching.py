"""S04: matching de granja, pienso y silo (SDD §5.2). Sin red."""
import unittest

from PedidoPienso.pp_matching import norm, resolve, words_to_digits

GRANJAS = [
    ("34300", "Lleixa Colomé"),
    ("0009", "Los Olivos"),
    ("0019", "Los Olmos"),
    ("0012", "Almendros"),
]
PIENSOS = [
    ("CC-11", "Iniciación engorde"),
    ("CC-21", "Transición engorde"),
    ("CC-31", "Crecimiento engorde"),
    ("CC-41", "Acabado engorde"),
    ("MA-01", "Gestación madres"),
]
SILOS = [("1", ""), ("2", ""), ("3", "")]


class WordsToDigitsTest(unittest.TestCase):
    def test_numeros_hasta_miles(self):
        casos = {
            "dos": "2",
            "treinta y uno": "31",
            "mil": "1000",
            "diez mil quinientos": "10500",
            "treinta y cuatro mil trescientos": "34300",
            "silo dos": "silo 2",
        }
        for texto, esperado in casos.items():
            self.assertEqual(words_to_digits(texto), esperado, texto)

    def test_norm(self):
        self.assertEqual(norm("CC31"), "cc 31")
        self.assertEqual(norm("10.000"), "10000")
        self.assertEqual(norm("LOS ÓLIVOS!"), "los olivos")


class ResolveTest(unittest.TestCase):
    def check_ok(self, candidatos, codigo, *textos):
        for texto in textos:
            r = resolve(texto, candidatos)
            self.assertEqual((r["status"], r["value"]), ("ok", codigo), texto)

    def test_granja(self):
        self.check_ok(GRANJAS, "0009", "granja 9", "granja nueve", "los olivos", "LOS ÓLIVOS")
        self.check_ok(GRANJAS, "34300", "34300", "treinta y cuatro mil trescientos")

    def test_granja_ambigua(self):
        r = resolve("los ol", GRANJAS)
        self.assertEqual((r["status"], r["value"]), ("choice", None))
        self.assertEqual(sorted(o.split(" - ")[0] for o in r["opciones"]), ["0009", "0019"])
        r = resolve("granja los", GRANJAS)
        self.assertEqual((r["status"], r["value"]), ("choice", None))
        self.assertEqual(sorted(o.split(" - ")[0] for o in r["opciones"]), ["0009", "0019"])

    def test_numero_y_nombre_se_contradicen(self):
        for texto, codigos in (("granja 9 los olmos", ["0009", "0019"]),
                               ("granja 19 los olivos", ["0019", "0009"])):
            r = resolve(texto, GRANJAS)
            self.assertEqual((r["status"], r["value"]), ("choice", None), texto)
            self.assertEqual([o.split(" - ")[0] for o in r["opciones"]], codigos, texto)

    def test_numero_con_nombre_correcto_o_relleno(self):
        self.check_ok(GRANJAS, "0009", "granja 9 los olivos", "a la granja 9", "la 9 por favor")
        self.check_ok(PIENSOS, "CC-31", "crecimiento engorde 31")

    def test_silo(self):
        self.check_ok(SILOS, "2", "silo dos", "silo 2")

    def test_pienso(self):
        self.check_ok(PIENSOS, "CC-31", "crecimiento treinta y uno",
                      "pienso crecimiento 31", "CC31", "cc-31")

    def test_sin_coincidencia(self):
        for texto in ("xyz", "", None):
            r = resolve(texto, GRANJAS)
            self.assertEqual((r["status"], r["value"]), ("none", None), repr(texto))


if __name__ == "__main__":
    unittest.main()
