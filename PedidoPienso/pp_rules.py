"""Reglas de negocio de PedidoPienso. No crea pedidos ni toca el estado del agente.

validate_pedido(pedidos, brain_api) -> {
    "ok": bool,
    "pedido": dict,          # pedido normalizado (codigos oficiales, kilos numericos en str)
    "problem": None | {"code", "campo", "text", "voice"},   # el primer problema, uno cada vez
    "info": None | {"granja", "nombre", "silos", "etapa", "pienso_principal", "descripcion", "pendiente",
                    "minimo", "hasta", "siguiente", "sugerencia"}  (ENGORDE) | {"granja", "silos", "madres"} (MADRES),
    # pendiente = Prevista - Real (lo que falta, regla opcional 5); minimo = min - Real (lo justo para
    # pasar de etapa, si el usuario pide "lo mínimo"). sugerencia: Lineas propuestas SIN silo (Silo "").
    "pedidos": [dict],       # pedido ya dividido en trozos de 5000-27000 kg (regla opcional 2); [pedido] si no
}
"""
import copy
import math
import re
from datetime import datetime, timedelta

from PedidoPienso.pp_matching import norm, resolve

KILOS_MIN_PEDIDO = 5000
KILOS_MAX_PEDIDO = 27000
HORA_CORTE = 13


class BrainError(Exception):
    pass


def _call(api, name, *args, **kwargs):
    try:
        return api[name](*args, **kwargs)
    except Exception as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        raise BrainError(status) from exc


def default_pedido():
    return {"Granja": "", "FechaPedido": "", "LoteGranja": "", "Lineas": [], "Observaciones": ""}


def fmt_kg(valor):
    return str(int(valor)) if float(valor).is_integer() else str(valor)


def dias_txt(dias):
    """'1 día' / 'N días' con N = piso de los dias, minimo 1: el recordatorio y el agente dicen lo mismo."""
    n = max(1, math.floor(dias))
    return "%d %s" % (n, "día" if n == 1 else "días")


def parse_kilos(valor):
    """'6.000', '6000 kg', 6000 -> 6000.0. Vacio -> None. Basura -> -1 (invalido)."""
    if valor is None or str(valor).strip() == "":
        return None
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return float(valor) if math.isfinite(valor) else -1.0
    crudo = str(valor).strip()
    # norm() convierte "seis mil" -> "6000" y "6.000" -> "6000", pero borra el signo: negativos aparte
    tokens = [t for t in norm(crudo).split() if t not in ("kg", "kilo", "kilos")]
    if len(tokens) == 2 and tokens[0] == "menos" and tokens[1].isdigit():
        return -float(tokens[1])
    if not crudo.startswith("-") and len(tokens) == 1 and tokens[0].isdigit():
        return float(tokens[0])
    try:
        n = float(crudo.lower().replace("kg", "").replace(",", ".").strip())
        return n if math.isfinite(n) else -1.0
    except ValueError:
        return -1.0


def fecha_entrega(ahora, fecha_usuario=None):
    """Fecha de entrega YYYYMMDD con corte a las 13:00 (regla opcional 6)."""
    tarde = ahora.hour >= HORA_CORTE
    hoy = ahora.date()
    if fecha_usuario:
        try:
            pedida = datetime.strptime(str(fecha_usuario).strip(), "%Y%m%d").date()
        except ValueError:
            pedida = None
        if pedida and pedida > hoy:
            if pedida.weekday() < 5:
                return pedida.strftime("%Y%m%d")
            lunes = pedida + timedelta(days=7 - pedida.weekday())
            return (lunes + timedelta(days=1 if tarde else 0)).strftime("%Y%m%d")
    if hoy.weekday() == 4:  # viernes: lunes antes del corte, martes despues
        return (hoy + timedelta(days=4 if tarde else 3)).strftime("%Y%m%d")
    entrega = hoy + timedelta(days=2 if tarde else 1)
    while entrega.weekday() >= 5:
        entrega += timedelta(days=1)
    return entrega.strftime("%Y%m%d")


def _problem(code, campo, text, voice=None):
    return {"code": code, "campo": campo, "text": text, "voice": voice or text}


def _choice(campo, pregunta, opciones, voice):
    return _problem("CHOICE", campo, "{}\n{}".format(pregunta, "\n".join(opciones)), voice)


def validate_pedido(pedidos, brain_api, ahora=None):
    pedidos = [p for p in (pedidos or []) if isinstance(p, dict)]
    pedido = copy.deepcopy(pedidos[0]) if pedidos else default_pedido()
    state = {"info": None}
    try:
        problem = _validate(pedidos, pedido, brain_api, ahora or datetime.now(), state)
    except BrainError as exc:
        problem = _problem(
            "BRAIN_ERROR", "",
            "No puedo consultar los datos ahora ({}). Inténtalo de nuevo.".format(exc.args[0] or "error"),
            "No puedo consultar los datos ahora. Inténtalo de nuevo.",
        )
    pedidos_div = [pedido]
    if problem is None:
        pedidos_div = dividir_pedido(pedido)
        if len(pedidos_div) > 1:
            problem = _validar_trozos(pedidos_div, brain_api, ahora or datetime.now())
            if problem:
                pedidos_div = [pedido]
    return {"ok": problem is None, "pedido": pedido, "problem": problem, "info": state["info"], "pedidos": pedidos_div}


def _validate(pedidos, pedido, api, ahora, state):
    # --- R7 + R1: granja oficial y una sola granja por pedido
    if not str(pedido.get("Granja") or "").strip():
        return _problem("MISSING", "Granja", "¿Para qué granja es el pedido? Dime el código o el nombre.",
                        "¿Para qué granja es el pedido?")
    farms = _call(api, "get_farms", vigente_only=False).get("farms", [])
    candidatos = [(f["Granja"], f.get("Nombre", "")) for f in farms]

    codigos = []
    for p in pedidos:
        texto = str(p.get("Granja") or "").strip()
        if not texto:
            continue
        r = resolve(texto, candidatos)
        if r["status"] == "none":
            return _problem("FARM_NOT_FOUND", "Granja",
                            "No encuentro la granja '{}'. Dime el código o el nombre.".format(texto),
                            "No encuentro esa granja. Dime el código o el nombre.")
        if r["status"] == "choice":
            return _choice("Granja", "¿Qué granja?", r["opciones"], "Hay varias granjas parecidas. ¿Cuál quieres?")
        codigos.append(r["value"])
    if len(set(codigos)) > 1:
        return _problem("MULTI_FARM", "Granja",
                        "Un pedido solo puede ser de una granja ({}). ¿Cuál quieres?".format(", ".join(sorted(set(codigos)))),
                        "Un pedido solo puede ser de una granja. ¿Cuál quieres?")
    granja = codigos[0]
    pedido["Granja"] = granja
    for otro in pedidos[1:]:  # mismo granja repetida en varios elementos -> un solo pedido
        pedido["Lineas"] = list(pedido.get("Lineas") or []) + list(otro.get("Lineas") or [])

    # --- R3: existe y vigente
    try:
        farm = _call(api, "get_farm", granja).get("farm") or {}
    except BrainError as exc:
        if exc.args[0] == 404:
            return _problem("FARM_NOT_FOUND", "Granja", "La granja {} no existe. Dime otra.".format(granja),
                            "Esa granja no existe. Dime otra.")
        raise
    nombre = farm.get("Nombre") or ""
    if farm.get("Vigente") is not True:
        return _problem("FARM_NOT_VIGENTE", "Granja",
                        "La granja {} {} no está vigente. No se puede pedir. Dime otra granja.".format(granja, nombre),
                        "Esa granja no está vigente. Dime otra granja.")

    # --- R4: lote activo
    lots = _call(api, "get_farm_lots", granja).get("lots", [])
    activos = [str(l["Lote"]) for l in lots if l.get("Estado") is True]
    if not activos:
        return _problem("NO_ACTIVE_LOT", "LoteGranja",
                        "La granja {} no tiene lote activo. No se puede pedir. Dime otra granja.".format(granja),
                        "Esa granja no tiene lote activo. Dime otra granja.")
    lote_txt = str(pedido.get("LoteGranja") or "").strip()
    if len(activos) == 1 and not lote_txt:
        pedido["LoteGranja"] = activos[0]
    else:
        r = resolve(lote_txt, [(l, "") for l in activos]) if lote_txt else {"status": "none"}
        if r["status"] == "ok":
            pedido["LoteGranja"] = r["value"]
        elif lote_txt and len(activos) == 1:
            return _problem("LOT_INVALID", "LoteGranja",
                            "El lote {} no está activo. El lote activo es el {}. ¿Uso ese?".format(lote_txt, activos[0]),
                            "Ese lote no está activo. ¿Uso el lote activo?")
        else:
            return _choice("LoteGranja", "La granja tiene varios lotes activos. ¿Cuál uso? Lotes:",
                           activos, "Hay varios lotes activos. ¿Cuál uso?")

    # --- Datos de la granja (una vez por validacion)
    silos = {str(s["Silo"]): float(s["Capacidad"]) for s in _call(api, "get_farm_silos", granja).get("silos", [])}
    program = _call(api, "get_farm_program", granja).get("program") or {}
    tipo = str(program.get("program_type") or farm.get("TipoGranja") or "").upper()
    rows = program.get("rows") or []
    if tipo == "MADRES":
        por_silo = {}
        for r in rows:
            por_silo.setdefault(str(r["Silo"]), []).append(r["Pienso"])
        state["info"] = {"granja": granja, "silos": silos, "madres": sorted(por_silo.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 0)}
    catalogo = {}
    for p in _call(api, "get_piensos").get("piensos", []):
        catalogo.setdefault(p["Pienso"], []).append(p)

    etapas = {}
    if tipo == "ENGORDE":
        for row in rows:
            e = int(float(row["Etapa"]))
            prevista, real = float(row["Prevista"]), float(row["Real"])
            etapas[e] = {
                "pienso": row["Pienso"], "descripcion": row.get("Descripcion", ""), "real": real,
                "prevista": prevista,
                "min": prevista * (1 - float(row["DesvioInf"]) / 100),
                "max": prevista * (1 + float(row["Desvio"]) / 100),
            }
        if not etapas:
            raise BrainError("programa vacio")
        con_consumo = [e for e in etapas if etapas[e]["real"] > 0]
        actual = max(con_consumo) if con_consumo else min(etapas)
        ultima = max(etapas)
        principal = etapas[actual]
        def cabe(e):  # lo que de verdad cabe en un pedido del pienso de la etapa e
            return max(0.0, min(etapas[e]["max"] - etapas[e]["real"], sum(silos.values())))
        # Etapa casi llena (no admite el mínimo por pedido) y su mínimo alcanzado: se propone la siguiente.
        objetivo, sugerencia = actual, None
        siguiente = actual + 1 if actual + 1 in etapas else None
        if cabe(actual) >= KILOS_MIN_PEDIDO:
            sugerencia = _sugerir(principal["pienso"], principal["prevista"] - principal["real"], cabe(actual))
        elif siguiente and principal["real"] >= principal["min"]:
            objetivo = siguiente
            sugerencia = _sugerir(etapas[siguiente]["pienso"], etapas[siguiente]["prevista"] - etapas[siguiente]["real"],
                                  cabe(siguiente))
        elif siguiente and principal["min"] - principal["real"] <= cabe(actual):
            # Mínimo de la etapa sin alcanzar y no cabe un pedido entero: pedido mixto (PP-10b). Lo justo
            # del pienso actual para llegar a su mínimo y el resto, hasta 5000, del de la etapa siguiente.
            objetivo = siguiente
            actual_k = math.ceil(principal["min"] - principal["real"])
            sugerencia = _mixto([(principal["pienso"], actual_k),
                                 (etapas[siguiente]["pienso"], KILOS_MIN_PEDIDO - actual_k)],
                                cabe(siguiente))
        dest = etapas[objetivo]
        state["info"] = {
            "granja": granja, "nombre": nombre, "silos": silos,
            "etapa": actual, "pienso_principal": principal["pienso"], "descripcion": principal["descripcion"],
            "pendiente": max(0.0, principal["prevista"] - principal["real"]),
            "minimo": max(0.0, principal["min"] - principal["real"]), "hasta": cabe(actual),
            "siguiente": etapas.get(actual + 1, {}).get("pienso"),
            "objetivo": objetivo, "pienso_objetivo": dest["pienso"], "hasta_objetivo": cabe(objetivo),
            "sugerencia": sugerencia,
        }

    # --- Lineas: pienso oficial y compatible con el circuito/etapa
    lineas = [l for l in (pedido.get("Lineas") or []) if isinstance(l, dict)]
    pedido["Lineas"] = lineas
    if not lineas:
        return _problem("MISSING", "Pienso", *_pregunta_pienso(state["info"]))

    candidatos_pienso = [(c, entries[0].get("Descripcion", "")) for c, entries in catalogo.items()]
    etapa_linea = []  # (etapa, es_secundario) por linea, solo ENGORDE
    for linea in lineas:
        texto = str(linea.get("Pienso") or "").strip()
        if not texto and tipo == "MADRES":
            # Silo dicho sin pienso: el silo decide. Con un pienso se usa ese; con varios se pregunta
            # solo cuál, conservando kilos y silo (nunca se elige por el usuario).
            silos_linea, opciones = [], []
            for lp in linea.get("LineasPienso") or []:
                r = resolve(str((lp or {}).get("Silo") or ""), [(s, "") for s in silos])
                if r["status"] == "ok" and r["value"] not in silos_linea:
                    silos_linea.append(r["value"])
                    opciones += [p for p in por_silo.get(r["value"], []) if p not in opciones]
            if len(opciones) == 1:
                texto = linea["Pienso"] = opciones[0]
            elif opciones:
                pregunta = "¿{} para el silo {}?".format(" o ".join(opciones), ", ".join(silos_linea))
                return _problem("CHOICE", "Pienso", pregunta, pregunta)
        if not texto:
            return _problem("MISSING", "Pienso", *_pregunta_pienso(state["info"]))
        r = resolve(texto, candidatos_pienso)
        if r["status"] == "none":
            # Se quita de la línea (los kilos se quedan): si no, la frase siguiente vuelve a tropezar con él.
            linea["Pienso"] = ""
            pregunta, voz = _pregunta_pienso(state["info"])
            return _problem("PIENSO_NOT_FOUND", "Pienso", "No hay ningún pienso '{}'.\n{}".format(texto, pregunta),
                            "No hay ese pienso. " + voz)
        if r["status"] == "choice":
            return _choice("Pienso", "¿Qué pienso?", r["opciones"], "Hay varios piensos parecidos. ¿Cuál quieres?")
        code = r["value"]
        linea["Pienso"] = code
        entries = catalogo[code]
        es_madres = all(e.get("Etapa") is None for e in entries)

        if tipo == "MADRES":
            if not es_madres:
                return _problem("PIENSO_WRONG_CIRCUIT", "Pienso",
                                "El pienso {} es de engorde y la granja {} es de madres. Pide otro.".format(code, granja),
                                "Ese pienso no está disponible para esta granja.")
            continue
        if es_madres:
            return _problem("PIENSO_WRONG_CIRCUIT", "Pienso",
                            "El pienso {} es de madres y la granja {} es de engorde. Pide otro.".format(code, granja),
                            "Ese pienso no está disponible para esta granja.")
        stages = sorted({int(e["Etapa"]) for e in entries if e.get("Etapa") is not None})
        medicado = any(e.get("Medicado") is True for e in entries)
        main_stage = next((e for e, d in etapas.items() if d["pienso"] == code), None)
        etapa = main_stage if main_stage is not None else (actual if actual in stages else None)
        if medicado and (etapa == ultima or (etapa is None and actual == ultima)):
            return _problem("MEDICATED_LAST_STAGE", "Pienso",
                            "La granja está en la última etapa: no se permite pienso medicado ({}). Pide otro.".format(code),
                            "En la última etapa no se permite pienso medicado.")
        if main_stage is None:
            if etapa is None:
                return _problem("SECONDARY_NOT_ALLOWED", "Pienso",
                                "El pienso {} no es de la etapa actual ({}). Pide {}.".format(code, actual, principal["pienso"]),
                                "Este pienso no está disponible en la granja-etapa actual.")
        elif etapa < actual:
            return _problem("PIENSO_WRONG_STAGE", "Pienso",
                            "Este pienso no está disponible en la granja-etapa actual ({}). Pide {}.".format(actual, principal["pienso"]),
                            "Este pienso no está disponible en la granja-etapa actual.")
        etapa_linea.append((etapa, main_stage is None))

    # --- R8 por linea + R7 silo oficial
    plano = []  # (indice_linea, pienso, kilos, silo)
    propuesta = {}  # pienso -> kilos propuestos (solo si se propuso algo)
    for l in (state["info"] or {}).get("sugerencia") or []:
        propuesta[l["Pienso"]] = sum(float(lp["Kilos"]) for lp in l["LineasPienso"])
    if propuesta and _kilos_por_pienso(lineas) == propuesta and not any(
            str(lp.get("Silo") or "").strip() for l in lineas for lp in l.get("LineasPienso") or [] if isinstance(lp, dict)):
        # Propuesta aceptada ("pide lo que falta", "sí"): falta el silo, que se pregunta siempre.
        return _problem("MISSING", "Silo", *_pregunta_pienso(state["info"]))
    for i, linea in enumerate(lineas):
        partes = [lp for lp in (linea.get("LineasPienso") or []) if isinstance(lp, dict)]
        problema = _repartir(linea, partes, silos, propuesta.get(linea["Pienso"]))
        if problema:
            return problema
        partes = linea["LineasPienso"]
        if not partes:
            return _problem("MISSING", "Kilos", "¿Cuántos kilos de {} y en qué silo?".format(linea["Pienso"]),
                            "¿Cuántos kilos y en qué silo?")
        for lp in partes:
            kilos = parse_kilos(lp.get("Kilos"))
            if kilos is None:
                return _problem("MISSING", "Kilos", "¿Cuántos kilos de {}?".format(linea["Pienso"]), "¿Cuántos kilos?")
            if kilos <= 0:
                return _problem("KILOS_INVALID", "Kilos", "Los kilos deben ser un número mayor que cero. ¿Cuántos?",
                                "Los kilos deben ser mayores que cero.")
            lp["Kilos"] = fmt_kg(kilos)
            silo_txt = str(lp.get("Silo") or "").strip()
            if not silo_txt:
                return _problem("MISSING", "Silo",
                                "¿En qué silo van los {} kg de {}? Silos: {}.".format(lp["Kilos"], linea["Pienso"], ", ".join(silos)),
                                "¿En qué silo?")
            r = resolve(silo_txt, [(s, "") for s in silos])
            if r["status"] != "ok":
                return _problem("SILO_NOT_FOUND", "Silo",
                                "El silo {} no es de la granja {}. Silos: {}.".format(silo_txt, granja, ", ".join(silos)),
                                "Ese silo no es de esta granja.")
            lp["Silo"] = r["value"]
            plano.append((i, linea["Pienso"], kilos, r["value"]))

    # --- R5: capacidad sumando todas las lineas de cada silo
    por_silo = {}
    for _, _, kilos, silo in plano:
        por_silo[silo] = por_silo.get(silo, 0.0) + kilos
    for silo, total_silo in por_silo.items():
        if total_silo > silos[silo]:
            return _problem("SILO_OVER_CAPACITY", "Kilos",
                            "El silo {} admite {} kg y pides {}. Corrige kilos o silo.".format(silo, fmt_kg(silos[silo]), fmt_kg(total_silo)),
                            "Ese silo no admite tantos kilos. Corrige kilos o silo.")

    # --- R6: programa
    if tipo == "MADRES":
        permitidos = {}
        for row in rows:
            permitidos.setdefault(str(row["Silo"]), set()).add(row["Pienso"])
        for _, pienso, _, silo in plano:
            if pienso not in permitidos.get(silo, set()):
                validos = ", ".join(sorted(permitidos.get(silo, set()))) or "ninguno"
                return _problem("PIENSO_WRONG_SILO", "Silo",
                                "El silo {} solo admite: {}. Cambia el pienso o el silo.".format(silo, validos),
                                "Ese pienso no va en ese silo.")
    elif tipo == "ENGORDE":
        kilos_etapa = {e: 0.0 for e in etapas}
        secundarios = {e: 0.0 for e in etapas}
        for (i, _, kilos, _) in plano:
            etapa, secundario = etapa_linea[i]
            kilos_etapa[etapa] += kilos
            if secundario:
                secundarios[etapa] += kilos
        proyectado = {e: etapas[e]["real"] + kilos_etapa[e] for e in etapas}
        for etapa in sorted({e for e, _ in etapa_linea}):
            for k in range(actual, etapa):
                if proyectado[k] < etapas[k]["min"]:
                    faltan = etapas[k]["min"] - proyectado[k]
                    return _problem("STAGE_MIN_NOT_REACHED", "Pienso",
                                    "Faltan {} kg de etapa {} ({}) para pasar a la etapa {}.".format(
                                        fmt_kg(round(faltan)), k, etapas[k]["pienso"], etapa),
                                    "Aún no se puede pasar a la siguiente etapa.")
        for etapa in sorted(etapas):
            if kilos_etapa[etapa] and proyectado[etapa] > etapas[etapa]["max"]:
                quedan = max(0.0, etapas[etapa]["max"] - etapas[etapa]["real"])
                siguiente = etapas.get(etapa + 1, {}).get("pienso")
                extra = " o pide {} de la etapa {}".format(siguiente, etapa + 1) if siguiente else ""
                return _problem("STAGE_MAX_EXCEEDED", "Kilos",
                                "Solo quedan {} kg hasta el máximo de la etapa {}. Reduce kilos{}.".format(
                                    fmt_kg(round(quedan)), etapa, extra)
                                + (_rango(state["info"]) if etapa == actual else ""),
                                "Superas el máximo de la etapa. Reduce los kilos.")
            pendiente = max(0.0, etapas[etapa]["prevista"] - etapas[etapa]["real"])
            if secundarios[etapa] > pendiente:
                return _problem("SECONDARY_OVER_PENDING", "Kilos",
                                "Del pienso secundario solo puedes pedir {} kg en la etapa {}.".format(
                                    fmt_kg(round(pendiente)), etapa),
                                "Demasiados kilos de pienso secundario.")

    # --- R8: total del pedido
    total = sum(k for _, _, k, _ in plano)
    if total < KILOS_MIN_PEDIDO:
        return _problem("TOTAL_UNDER_MIN", "Kilos",
                        "El total es {} kg. El mínimo son 5000 kg. Añade kilos.".format(fmt_kg(total))
                        + _rango(state["info"]),
                        "El pedido no llega al mínimo de cinco mil kilos.")
    # > 27000 kg no se rechaza: validate_pedido lo divide (regla opcional 2) y valida cada trozo por separado,
    # porque un trozo sin los kilos de la etapa anterior puede no llegar al minimo de etapa.

    # Mismo pienso + silo -> una sola linea (los trozos de un pedido dividido vuelven juntos del LLM)
    juntas = {}
    for _, pienso, kilos, silo in plano:
        juntas.setdefault(pienso, {})[silo] = juntas.get(pienso, {}).get(silo, 0.0) + kilos
    pedido["Lineas"] = [{"Pienso": p, "LineasPienso": [{"Kilos": fmt_kg(k), "Silo": s} for s, k in por.items()]}
                        for p, por in juntas.items()]
    pedido["FechaPedido"] = fecha_entrega(ahora, pedido.get("FechaPedido"))
    pedido["Observaciones"] = str(pedido.get("Observaciones") or "")
    return None


def _validar_trozos(trozos, api, ahora):
    """Regla opcional 2: cada pedido generado cumple por si solo las reglas obligatorias."""
    for n, trozo in enumerate(trozos, 1):
        try:
            problem = _validate([trozo], copy.deepcopy(trozo), api, ahora, {"info": None})
        except BrainError:
            problem = _problem("BRAIN_ERROR", "", "No puedo consultar los datos ahora. Inténtalo de nuevo.")
        if problem:
            return _problem(
                "SPLIT_INVALID", "Kilos",
                "Pasa de 27000 kg y al dividirlo el pedido {} no cumple: {} Pide como máximo 27000 kg.".format(
                    n, problem["text"]),
                "Al dividir el pedido una parte no cumple las reglas. Pide como máximo veintisiete mil kilos.")
    return None


def dividir_pedido(pedido):
    """Divide un pedido valido de mas de 27000 kg en N pedidos de la misma granja, todos entre 5000 y 27000 kg.
    N = ceil(total / 27000) y los kilos se reparten a partes casi iguales (>= 13500 kg cada uno)."""
    partes = [[linea["Pienso"], float(lp["Kilos"]), lp["Silo"]]
              for linea in pedido.get("Lineas") or [] for lp in linea.get("LineasPienso") or []]
    total = sum(k for _, k, _ in partes)
    n = math.ceil(total / KILOS_MAX_PEDIDO)
    if n <= 1:
        return [pedido]
    base = math.floor(total / n)
    objetivos, resto = [], total - base * n  # resto < n: como mucho +1 kg por pedido, ninguno pasa de 27000
    for _ in range(n):
        extra = min(1.0, resto)
        objetivos.append(base + extra)
        resto -= extra
    pedidos, i = [], 0
    for meta in objetivos:
        lineas, falta = {}, meta
        while falta > 1e-6 and i < len(partes):
            pienso, kilos, silo = partes[i]
            toma = min(kilos, falta)
            lineas.setdefault(pienso, []).append({"Kilos": fmt_kg(toma), "Silo": silo})
            falta -= toma
            partes[i][1] -= toma
            if partes[i][1] <= 1e-6:
                i += 1
        trozo = copy.deepcopy(pedido)
        trozo["Lineas"] = [{"Pienso": p, "LineasPienso": lps} for p, lps in lineas.items()]
        pedidos.append(trozo)
    return pedidos


def _sugerir(pienso, pendiente, hasta):
    """Pedido propuesto del pienso de la etapa: lo pendiente hasta la Prevista (Prevista - Real), subido
    a 100 kg y al mínimo por pedido, y recortado a lo que cabe (máximo de la etapa y silos de la granja).
    Más de 27000 kg no se recorta: validate_pedido lo divide en varios pedidos y la pregunta lo dice."""
    if hasta < KILOS_MIN_PEDIDO:
        return None
    kilos = min(math.floor(hasta), max(KILOS_MIN_PEDIDO, math.ceil(max(0.0, pendiente) / 100) * 100))
    return _mixto([(pienso, kilos)], hasta)


def _mixto(piezas, hasta_ultima):
    """[(pienso, kilos)] -> Lineas SIN silo (Silo ""): el silo lo dice siempre el usuario, nunca se
    elige por él. None si la última pieza supera lo que admite su etapa (hasta_ultima ya incluye silos)."""
    if piezas[-1][1] > hasta_ultima:
        return None
    return [{"Pienso": p, "LineasPienso": [{"Kilos": fmt_kg(k), "Silo": ""}]} for p, k in piezas]


_SEP_SILOS = re.compile(r"\s*(?:,|/|&|\+|\by\b|\be\b|\bi\b)\s*")


def _repartir(linea, partes, silos, propuestos):
    """Varios silos con un solo total ("12300 en el 1 y el 3"), o silos sin kilos justo después de
    proponerlos ("en el 1 y el 3" tras "faltan 12300 kg"): reparte el total a partes iguales entre los
    silos dichos, sin pasar la capacidad de ninguno (lo que no cabe en uno pasa a los demás).
    Solo usa los silos que dijo el usuario. Devuelve un problema si no caben; si no hay nada que
    repartir deja la línea como estaba y la validación normal pregunta lo que falte."""
    linea["LineasPienso"] = partes
    nombres, con_kilos = [], []
    for lp in partes:
        kilos = parse_kilos(lp.get("Kilos"))
        if kilos is not None:
            con_kilos.append(kilos)
        nombres += [t for t in _SEP_SILOS.split(str(lp.get("Silo") or "").strip()) if t]
    if len(con_kilos) > 1 or not nombres or (con_kilos and len(nombres) == 1):
        return None  # kilos por silo, o un silo con sus kilos: caso normal
    total = con_kilos[0] if con_kilos else propuestos
    if not total or total <= 0:
        return None
    elegidos = []
    for t in nombres:
        r = resolve(t, [(s, "") for s in silos])
        if r["status"] != "ok":
            return None  # la validación normal dice qué silos hay
        if r["value"] not in elegidos:
            elegidos.append(r["value"])
    capacidad = sum(silos[s] for s in elegidos)
    if total > capacidad:
        return _problem("SILO_OVER_CAPACITY", "Silo",
                        "En el silo {} caben {} kg y son {} kg de {}. Añade otro silo o pide menos kilos.".format(
                            " y ".join(elegidos), fmt_kg(capacidad), fmt_kg(total), linea["Pienso"]),
                        "No caben en esos silos. Añade otro silo o pide menos kilos.")
    reparto, queda = {}, total
    orden = sorted(elegidos, key=lambda s: silos[s])  # de menor a mayor: el pequeño se llena antes
    for n, s in enumerate(orden):
        reparto[s] = queda if n == len(orden) - 1 else min(silos[s], math.floor(queda / (len(orden) - n)))
        queda -= reparto[s]
    linea["LineasPienso"] = [{"Kilos": fmt_kg(reparto[s]), "Silo": s} for s in elegidos]
    return None


def _rango(info):
    if not info or info.get("hasta", 0) < KILOS_MIN_PEDIDO:
        return ""
    return "\nDe {} puedes pedir de {} a {} kg.".format(
        info["pienso_principal"], KILOS_MIN_PEDIDO, fmt_kg(math.floor(info["hasta"])))


def sugerencia_texto(sugerencia):
    """"12300 kg de CC-31" o, si es mixto, "CC-31 1500 kg + CC-41 3500 kg". Sin silo: no se propone."""
    if len(sugerencia) > 1:
        return " + ".join("{} {} kg".format(l["Pienso"], _kilos_linea(l)) for l in sugerencia)
    return "{} kg de {}".format(_kilos_linea(sugerencia[0]), sugerencia[0]["Pienso"])


def _varios_pedidos(kilos):
    if kilos <= KILOS_MAX_PEDIDO:
        return ""
    return " Son más de {} kg: irá en {} pedidos.".format(KILOS_MAX_PEDIDO, math.ceil(kilos / KILOS_MAX_PEDIDO))


def _kilos_por_pienso(lineas):
    out = {}
    for l in lineas:
        for lp in l.get("LineasPienso") or []:
            kilos = parse_kilos((lp or {}).get("Kilos")) if isinstance(lp, dict) else None
            if kilos is None:
                return None
            out[l.get("Pienso")] = out.get(l.get("Pienso"), 0.0) + kilos
    return out


def _kilos_linea(linea):
    return fmt_kg(sum(float(lp["Kilos"]) for lp in linea["LineasPienso"]))


def _pregunta_pienso(info):
    """(texto, voz) de la pregunta de pienso: explica qué se puede pedir y, si se puede, propone un pedido."""
    if not info:
        return "¿Qué pienso quieres, cuántos kilos y en qué silo?", "¿Qué pienso quieres?"
    if "madres" in info:
        filas = ["silo {}: {}".format(s, " o ".join(p)) for s, p in info["madres"]]
        extra = ["(+{} más)".format(len(filas) - 5)] if len(filas) > 5 else []
        return ("Granja {} de madres. Cada silo lleva su pienso:\n{}\n¿Qué silo y cuántos kilos? Mínimo 5000 kg.".format(
                    info["granja"], "\n".join(filas[:5] + extra)),
                "Dime el silo y los kilos. Mínimo cinco mil.")
    granja = "{} (engorde)".format(info.get("nombre") or info["granja"])
    sug = info.get("sugerencia")
    pregunta_silo = "¿En qué silo o silos los pongo?"
    if info["objetivo"] != info["etapa"]:
        cabecera = "{}, etapa {} ({}) casi llena: solo admite {} kg.\nEtapa {}: {}".format(
            granja, info["etapa"], info["pienso_principal"], fmt_kg(math.floor(info["hasta"])),
            info["objetivo"], info["pienso_objetivo"])
        if not sug:
            return ("{}\nNo admite el mínimo de 5000 kg por pedido.".format(cabecera),
                    "Esta etapa no admite un pedido más.")
        if len(sug) > 1:
            return ("{}\nPara llegar a {} kg, mezcla las dos etapas: {}.\n¿En qué silo pongo cada pienso?".format(
                        cabecera, KILOS_MIN_PEDIDO, sugerencia_texto(sug)),
                    "Te propongo un pedido mixto de cinco mil kilos. ¿En qué silos lo pongo?")
        return ("{}\nTe propongo {}.{} {}".format(cabecera, sugerencia_texto(sug),
                                                  _varios_pedidos(float(_kilos_linea(sug[0]))), pregunta_silo),
                "Te propongo {} kilos de {}. ¿En qué silo los pongo?".format(_kilos_linea(sug[0]), sug[0]["Pienso"]))
    cabecera = "{}, etapa {}".format(granja, info["etapa"])
    if not sug:
        return ("{}: {}\nNo admite el mínimo de 5000 kg por pedido.".format(cabecera, info["pienso_principal"]),
                "Esta etapa no admite un pedido más.")
    pienso, kilos = sug[0]["Pienso"], float(_kilos_linea(sug[0]))
    pendiente = round(info["pendiente"])
    if pendiente == kilos:
        texto = "{}: faltan {} kg de {}.".format(cabecera, fmt_kg(kilos), pienso)
    elif pendiente < kilos:  # subido al mínimo por pedido
        texto = "{}: faltan {} kg de {}. El mínimo por pedido es {} kg: te propongo {}.".format(
            cabecera, fmt_kg(pendiente), pienso, KILOS_MIN_PEDIDO, fmt_kg(kilos))
    else:  # recortado a lo que cabe en la etapa y en los silos
        texto = "{}: faltan {} kg de {}, pero solo caben {}: te propongo {}.".format(
            cabecera, fmt_kg(pendiente), pienso, fmt_kg(kilos), fmt_kg(kilos))
    return ("{}{}\n{}".format(texto, _varios_pedidos(kilos), pregunta_silo),
            "{} {} kilos de {}. ¿En qué silo los pongo?".format(
                "Faltan" if pendiente == kilos else "Te propongo", fmt_kg(kilos), pienso))


def resumen(pedido, partes=None):
    """Resumen para la pantalla del reloj: una línea por dato, termina en lo que hay que decir.
    partes: el pedido ya dividido (validate_pedido()["pedidos"]); si son varios se dice en cuántos."""
    filas, total = ["Granja {}, lote {}".format(pedido["Granja"], pedido["LoteGranja"])], 0.0
    for linea in pedido.get("Lineas") or []:
        for lp in linea.get("LineasPienso") or []:
            filas.append("{} {} kg silo {}".format(linea["Pienso"], lp["Kilos"], lp["Silo"]))
            total += float(lp["Kilos"])
    filas.append("Total {} kg".format(fmt_kg(total)))
    n = len(partes or [])
    if n > 1:
        filas.append("En {} pedidos: {} kg".format(n, " + ".join(
            fmt_kg(sum(float(lp["Kilos"]) for l in p["Lineas"] for lp in l["LineasPienso"])) for p in partes)))
    fecha = pedido.get("FechaPedido") or ""
    if len(fecha) == 8:
        filas.append("Entrega {}/{}".format(fecha[6:8], fecha[4:6]))
    if pedido.get("Observaciones"):
        filas.append("Obs: {}".format(pedido["Observaciones"]))
    filas.append("¿Confirmo? Di sí o no")
    texto = "\n".join(filas)
    granja = int(pedido["Granja"]) if str(pedido["Granja"]).isdigit() else pedido["Granja"]
    en = " en {} pedidos".format(n) if n > 1 else ""
    voz = "Pedido de {} kilos{} para la granja {}. ¿Confirmo?".format(fmt_kg(total), en, granja)
    return texto, voz


def flatten_lines(pedido):
    return [
        {"pienso": linea["Pienso"], "kilos": float(lp["Kilos"]) if "." in str(lp["Kilos"]) else int(lp["Kilos"]),
         "silo": lp["Silo"]}
        for linea in pedido.get("Lineas") or []
        for lp in linea.get("LineasPienso") or []
    ]
