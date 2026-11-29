"""Texto del reconocimiento de voz del reloj que no es una orden: ruido, silencio o alucinación.

La transcripción la hace Brain con un modelo tipo Whisper. Con silencio o ruido inventa frases de sus datos de
entrenamiento (actas del pleno, subtítulos de vídeos). Los dos agentes responden "No te he oído bien" a eso y
dejan la conversación donde estaba, en vez de actuar sobre una frase que nadie dijo.
"""
import re
import unicodedata

# Frases típicas de alucinación en español. Se quitan del texto; si no queda nada con sentido, es ruido.
ALUCINACIONES = (
    "gracias senor presidente", "gracias senora presidenta", "gracias senorias", "gracias senoria",
    "subtitulos realizados por la comunidad de amara org", "subtitulos por la comunidad de amara org",
    "gracias por ver el video", "no olvides suscribirte", "suscribete", "musica", "aplausos", "risas",
)
# Si el texto EMPIEZA así (o contiene "amara org"), es una alucinación aunque traiga palabras de más.
PREFIJOS = ("subtitulos realizados por", "subtitulos por", "gracias por ver", "no olvides suscribirte", "suscribete")
RELLENO = {"eh", "ehh", "ah", "ahh", "em", "mm", "mmm", "hm", "hmm", "este", "pues", "bueno", "o", "a", "y"}


def _plano(texto):
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", t).split())


def es_ruido(texto):
    """True si el texto no trae nada que decir: vacío, muletillas o una alucinación conocida."""
    plano = _plano(texto)
    if plano.startswith(PREFIJOS) or " amara org" in " " + plano:
        return True
    t = " " + plano + " "
    for frase in ALUCINACIONES:
        t = t.replace(" " + frase + " ", " ")
    return all(p in RELLENO for p in t.split())


if __name__ == "__main__":
    for ruido in ("", "...", "eh", "Mmm, pues...", "Gracias. SEÑOR PRESIDENTE. Gracias, señoría.",
                  "Subtítulos realizados por la comunidad de Amara.org", "[Música]"):
        assert es_ruido(ruido), ruido
    for orden in ("sí", "no", "salir", "granja 1", "Gracias, señor presidente, quiero pienso para la granja 2",
                  "muchas gracias", "vale"):
        assert not es_ruido(orden), orden
    print("asr ok")
