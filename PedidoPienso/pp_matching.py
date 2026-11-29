"""Resolucion de texto de voz (granja, pienso, silo, lote) a codigos oficiales.

Solo stdlib. Nunca elige por el usuario: si hay duda devuelve "choice" o "none".
"""
import difflib
import re
import unicodedata

# ponytail: umbrales a ojo; ajustar con transcripciones reales del QA
FUZZY_OK = 0.80
FUZZY_GAP = 0.10
FUZZY_CHOICE = 0.60
MAX_OPCIONES = 5

STOPWORDS = {
    "granja", "silo", "silos", "pienso", "piensos", "lote", "el", "la", "los", "las",
    "de", "del", "numero", "num", "en", "al", "y", "codigo",
}

# Sin "un"/"una": "una granja" no debe convertirse en la granja 1.
UNIDADES = {
    "cero": 0, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
    "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
    "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuno": 21, "veintiun": 21,
    "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25,
    "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29,
    "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70,
    "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100, "doscientos": 200,
    "trescientos": 300, "cuatrocientos": 400, "quinientos": 500, "seiscientos": 600,
    "setecientos": 700, "ochocientos": 800, "novecientos": 900,
}


def strip_accents(texto):
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c))


def words_to_digits(texto):
    """'treinta y cuatro mil trescientos' -> '34300'. Texto ya normalizado."""
    out, total, actual, en_numero = [], 0, 0, False
    toks = texto.split()
    for i, tok in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if tok in UNIDADES:
            actual += UNIDADES[tok]
            en_numero = True
        elif tok == "mil":
            total += (actual or 1) * 1000
            actual, en_numero = 0, True
        elif tok == "y" and en_numero and ((UNIDADES.get(toks[i - 1], 0) in range(20, 100, 10) and 1 <= UNIDADES.get(nxt, 0) <= 9)
                                             or (toks[i - 1] == "mil" and UNIDADES.get(nxt, 0) >= 100)):
            continue
        else:
            if en_numero:
                out.append(str(total + actual))
                total, actual, en_numero = 0, 0, False
            out.append(tok)
    if en_numero:
        out.append(str(total + actual))
    return " ".join(out)


def norm(texto):
    texto = strip_accents(texto).lower()
    texto = re.sub(r"(\d)[.,](\d{3})\b", r"\1\2", texto)  # 6.000 -> 6000
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    texto = re.sub(r"([a-z])(\d)", r"\1 \2", texto)  # cc31 -> cc 31
    return words_to_digits(" ".join(texto.split()))


def _palabras(texto):
    return [t for t in norm(texto).split() if t not in STOPWORDS]


def _code_number(code):
    digits = re.findall(r"\d+", str(code))
    return int(digits[-1]) if digits else None


def _prefix_match(palabras, descripcion):
    cand = _palabras(descripcion)
    return bool(palabras) and all(any(c.startswith(p) for c in cand) for p in palabras)


def _coincidencias(palabras, descripcion):
    """Cuantas palabras dichas (de 3+ letras, para ignorar "a", "me") salen en la descripcion."""
    cand = _palabras(descripcion)
    return sum(any(c.startswith(p) for c in cand) for p in palabras if len(p) >= 3)


def _result(status, value=None, opciones=None):
    return {"status": status, "value": value, "opciones": (opciones or [])[:MAX_OPCIONES]}


def resolve(texto, candidatos):
    """candidatos = [(codigo_oficial, descripcion)]. Devuelve {status, value, opciones}.

    status: "ok" (value = codigo), "choice" (opciones = ["codigo - descripcion"]), "none".
    """
    descripciones = {c: d or "" for c, d in candidatos}
    etiquetas = {c: "{} - {}".format(c, d) if d else str(c) for c, d in candidatos}
    texto_tokens = norm(texto).split()
    tokens = [t for t in texto_tokens if t not in STOPWORDS]
    if not tokens:
        articulos = [t for t in texto_tokens if t in {"el", "la", "los", "las"}]
        if articulos:
            prefijos = [
                c for c, descripcion in descripciones.items()
                if norm(descripcion).split()[:len(articulos)] == articulos
            ]
            if prefijos:
                return _result("choice", opciones=[etiquetas[c] for c in prefijos])
        return _result("none")

    # 1. Codigo exacto ("CC-31", "cc31", "0009", "2")
    texto_n = " ".join(tokens)
    for code in descripciones:
        if " ".join(_palabras(code)) == texto_n:
            return _result("ok", code)

    palabras = [t for t in tokens if not t.isdigit()]
    numeros = [int(t) for t in tokens if t.isdigit()]

    # 2. Numero dicho contra la parte numerica del codigo ("granja 9" -> 0009)
    if numeros:
        hits = [c for c in descripciones if _code_number(c) in numeros]
        if len(hits) > 1 and palabras:
            hits = [c for c in hits if _prefix_match(palabras, descripciones[c] + " " + c)] or hits
        if len(hits) == 1:
            # Numero y nombre se contradicen ("granja 9 los olmos"): preguntar, no elegir.
            propias = _coincidencias(palabras, descripciones[hits[0]])
            otros = [c for c, d in descripciones.items() if _coincidencias(palabras, d) > propias]
            if otros:
                return _result("choice", opciones=[etiquetas[c] for c in hits + otros])
            return _result("ok", hits[0])
        if hits:
            return _result("choice", opciones=[etiquetas[c] for c in hits])
        if not palabras:
            return _result("none")

    # 3. Descripcion exacta, o todas las palabras como prefijo ("los ol" -> Olivos/Olmos)
    exactos = [c for c, d in descripciones.items() if _palabras(d) == palabras]
    if len(exactos) == 1:
        return _result("ok", exactos[0])
    prefijos = [c for c, d in descripciones.items() if _prefix_match(palabras, d)]
    if len(prefijos) == 1:
        return _result("ok", prefijos[0])
    if prefijos:
        return _result("choice", opciones=[etiquetas[c] for c in prefijos])

    # 4. Similitud difusa (errores de transcripcion: "olibos")
    objetivo = " ".join(palabras)
    scores = sorted(
        ((difflib.SequenceMatcher(None, objetivo, " ".join(_palabras(d))).ratio(), c)
         for c, d in descripciones.items()),
        reverse=True,
    )
    if not scores:
        return _result("none")
    best, code = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0.0
    if best >= FUZZY_OK and best - second >= FUZZY_GAP:
        return _result("ok", code)
    opciones = [etiquetas[c] for s, c in scores if s >= FUZZY_CHOICE]
    return _result("choice", opciones=opciones) if opciones else _result("none")
