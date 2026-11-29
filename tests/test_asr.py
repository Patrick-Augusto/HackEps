import unittest

from asr import es_ruido


class TestAsr(unittest.TestCase):
    def test_noise(self):
        for ruido in ("", None, "...", "eh", "Mmm, pues...", "Gracias. SEÑOR PRESIDENTE. Gracias, señoría.",
                      "Subtítulos realizados por la comunidad de Amara.org", "[Música]",
                      "¡Suscríbete al canal!", "Gracias por ver el vídeo, hasta la próxima",
                      "Subtítulos realizados por la comunidad de Amara.org. Gracias",
                      "Suscríbete al canal y dale al like"):
            self.assertTrue(es_ruido(ruido), repr(ruido))

    def test_real_commands(self):
        for orden in ("sí", "no", "salir", "granja 1", "Gracias, señor presidente, quiero pienso para la granja 2",
                      "muchas gracias", "vale", "gracias, quiero ver el pienso", "quiero suscribirme"):
            self.assertFalse(es_ruido(orden), orden)


if __name__ == "__main__":
    unittest.main()
