"""Prevision de pienso: estima lo que queda en los silos y prepara una pre-orden antes de que se vacien.

Contrato en docs/SDD_PREVISION.md §5-§8. Funciones puras (datos ya cargados, testables sin red ni SQLite)
mas I/O fino sobre el SQLite del UNO Q. verificar (P3) es el unico que llama a Brain: solo crea recordatorios.
Nunca crea pedidos en Brain: solo el agente PedidoPienso o /watch/preorden (tools/unoq/serve.py, dos BOOT
en la alarma), tras el "si" del granjero (I6).
"""
import json
import logging
import math
import os
import sqlite3
from datetime import datetime, timedelta

import requests

from insights import _rows, granjas, pedidos_reloj
from PedidoPienso.pp_rules import KILOS_MAX_PEDIDO, KILOS_MIN_PEDIDO, dias_txt, fecha_entrega, fmt_kg, validate_pedido

ESTADOS = ("pendiente", "aceptada", "descartada", "caducada")
log = logging.getLogger(__name__)


def _dia(fecha):
    return datetime.strptime(fecha, "%Y%m%d").date()


def motivo_no_elegible(f):
    """D5: solo engorde con un unico lote activo tiene kg/dia usable. f: un dict de insights.granjas; None si elegible."""
    i = f["info"]
    if f["tipo"] != "ENGORDE":
        return "no elegible: %s" % (f["tipo"] or "tipo desconocido").lower()
    if not i:
        return "no elegible: sin lote activo"
    if len(i["lotes"]) > 1:
        return "no elegible: varios lotes"
    if not i.get("kg_dia"):
        return "no elegible: sin consumo en Brain"
    return None


def consumo_diario(granja):
    """kg/dia de la granja (un dict de insights.granjas): info["kg_dia"] de insights.lote.
    None si madres, sin lote o varios lotes (D5): lote() solo da kg_dia con un unico lote con consumo."""
    return (granja.get("info") or {}).get("kg_dia")


def estoque_hoy(puntos, entregas, kg_dia, ahora):
    """{silo: kg} hoy: ultimo punto manual + entregas con fecha_entrega posterior al punto y <= hoy
    - kg_dia * dias desde el punto * (capacidad_silo / capacidad_total). Nunca < 0 ni > capacidad del silo.
    Silo sin punto manual -> None (la granja queda "sin datos" y no alerta).

    puntos: [{"silo", "capacidad", "ts", "kg"}], un elemento por silo (ts/kg None sin punto; ver ultimos_puntos).
    entregas: [{"fecha_entrega" YYYYMMDD, "silos": {silo: kg}}] (insights.pedidos_reloj "entregas").
    ahora: hora local naive (como pp_rules); ts epoch se pasa a hora local."""
    cap_total = sum(float(p["capacidad"] or 0) for p in puntos)
    hoy = ahora.strftime("%Y%m%d")
    out = {}
    for p in puntos:
        if p["ts"] is None:
            out[p["silo"]] = None
            continue
        desde = datetime.fromtimestamp(p["ts"])
        llega = sum(float(e["silos"].get(p["silo"]) or 0) for e in entregas
                    if desde.strftime("%Y%m%d") < e["fecha_entrega"] <= hoy)
        dias = max(0.0, (ahora - desde).total_seconds() / 86400)
        cuota = float(p["capacidad"] or 0) / cap_total if cap_total else 0.0
        out[p["silo"]] = min(float(p["capacidad"] or 0), max(0.0, float(p["kg"]) + llega - kg_dia * dias * cuota))
    return out


def plazo_entrega(ahora):
    """Dias hasta la entrega: pp_rules.fecha_entrega(ahora) - hoy."""
    return (_dia(fecha_entrega(ahora)) - ahora.date()).days


def dias_hasta_vacio(total_kg, kg_dia):
    """total_kg / kg_dia."""
    return total_kg / kg_dia


def debe_alertar(dias_vacio, plazo):
    """dias_vacio <= plazo + 1 dia de margen (D3)."""
    return dias_vacio <= plazo + 1


def serie_14d(total_kg, kg_dia, entregas_futuras, ahora):
    """[{"fecha", "kg"}] de los proximos 14 dias (hoy incluido, fecha ISO), para el grafico del BI.
    Cada dia: lo de ayer - kg_dia (nunca < 0) + lo que llega ese dia. Las entregas de hoy ya estan en total_kg."""
    hoy, kg, out = ahora.date(), float(total_kg), []
    for i in range(14):
        dia = hoy + timedelta(days=i)
        if i:
            kg = max(0.0, kg - kg_dia) + sum(sum(e["silos"].values()) for e in entregas_futuras
                                             if e["fecha_entrega"] == dia.strftime("%Y%m%d"))
        out.append({"fecha": dia.isoformat(), "kg": round(kg, 1)})
    return out


def en_camino(entregas, ahora):
    """I9 (parte del reloj): hay un pedido con fecha_entrega >= hoy. La pre-orden aceptada la suma en_transito."""
    return any(e["fecha_entrega"] >= ahora.strftime("%Y%m%d") for e in entregas)


def en_transito(granja, entregas, ahora, db=None):
    """I9 completo (verificar y el panel): pedido del reloj en camino o pre-orden aceptada con entrega >= hoy."""
    return en_camino(entregas, ahora) or bool(_rows(
        "SELECT 1 FROM preorden WHERE granja = ? AND estado = 'aceptada' AND fecha_entrega >= ?",
        (granja, ahora.strftime("%Y%m%d")), db))


def entregas_reloj(granja, db=None, pedidos=None):
    """Entregas de los pedidos del reloj de la granja (turns), sin repetir pedido_id.
    pedidos: los de insights.granjas (g["pedidos"]), para no releer turns por granja."""
    pedidos = pedidos_reloj(granja, db) if pedidos is None else pedidos
    return [e for p in pedidos for e in p["entregas"] if e["granja"] == granja]


def ultimos_puntos(granja, db=None):
    """Por silo del snapshot con capacidad > 0: capacidad + ultimo punto manual del panel (ts/kg None si no hay).
    Un silo de capacidad 0 no guarda pienso (el panel no le admite nivel): fuera, o dejaria la granja "sin datos"."""
    return _rows("SELECT s.silo, s.capacidad, n.ts, n.kg FROM silos s LEFT JOIN silo_nivel n ON n.rowid = "
                 "(SELECT rowid FROM silo_nivel WHERE granja = s.granja AND silo = s.silo AND origen = 'manual' "
                 "ORDER BY ts DESC, rowid DESC LIMIT 1) WHERE s.granja = ? AND s.capacidad > 0 ORDER BY s.silo", (granja,), db)


def brain_snapshot(db=None):
    """Brain API de solo lectura sobre el snapshot SQLite del colector: mismas formas que app/tests.fakes,
    sin red. SQLite guarda los booleanos como 0/1 y validate_pedido compara con `is True`: aqui vuelven a bool."""
    def farm(f):
        return {"Granja": f["granja"], "Nombre": f["nombre"], "Localidad": f["localidad"],
                "TipoGranja": f["tipo"], "Vigente": bool(f["vigente"])}

    def get_farms(vigente_only=True):
        farms = [farm(f) for f in _rows("SELECT * FROM farms ORDER BY granja", db=db) if f["vigente"] or not vigente_only]
        return {"count": len(farms), "farms": farms}

    def get_farm(granja):
        r = _rows("SELECT * FROM farms WHERE granja = ?", (granja,), db)
        if not r:
            raise LookupError(granja)  # ponytail: validate_pedido lo ve como BRAIN_ERROR, no como 404
        return {"farm": farm(r[0])}

    def get_farm_lots(granja):
        lots = [{"Granja": granja, "Lote": l["lote"], "Cantidad": l["cantidad"], "Estado": bool(l["activo"]),
                 "FechaEntrada": l["fecha_entrada"]} for l in _rows("SELECT * FROM lots WHERE granja = ?", (granja,), db)]
        return {"count": len(lots), "lots": lots}

    def get_farm_silos(granja):
        silos = [{"Granja": granja, "Silo": s["silo"], "Capacidad": s["capacidad"]}
                 for s in _rows("SELECT * FROM silos WHERE granja = ? ORDER BY silo", (granja,), db)]
        return {"count": len(silos), "silos": silos}

    def get_farm_program(granja):
        tipo = _rows("SELECT tipo FROM farms WHERE granja = ?", (granja,), db)
        claves = {"etapa": "Etapa", "silo": "Silo", "pienso": "Pienso", "descripcion": "Descripcion",
                  "prevista": "Prevista", "real": "Real", "desvio": "Desvio", "desvio_inf": "DesvioInf"}
        rows = [dict({claves[k]: v for k, v in r.items() if k in claves and v is not None}, Granja=granja)
                for r in _rows("SELECT * FROM program WHERE granja = ?", (granja,), db)]  # ENGORDE: Etapa; MADRES: Silo
        return {"program": {"program_type": tipo[0]["tipo"] if tipo else None, "rows": rows}}

    def get_piensos():
        piensos = [{"Pienso": p["pienso"], "Descripcion": p["descripcion"], "Etapa": p["etapa"],
                    "Medicado": bool(p["medicado"]), "Principal": bool(p["principal"])}
                   for p in _rows("SELECT * FROM piensos", db=db)]
        return {"count": len(piensos), "piensos": piensos}

    return {"get_farms": get_farms, "get_farm": get_farm, "get_farm_lots": get_farm_lots,
            "get_farm_silos": get_farm_silos, "get_farm_program": get_farm_program, "get_piensos": get_piensos}


def preorden(granja, estoque, kg_dia, brain_api, ahora=None):
    """{"lineas", "kilos"} o None (contrato §6). El motivo del None: preorden_motivo."""
    return preorden_motivo(granja, estoque, kg_dia, brain_api, ahora)[0]


def preorden_motivo(granja, estoque, kg_dia, brain_api, ahora=None):
    """(pre-orden | None, motivo | None). kg = ceil(kg_dia * 7 / 100) * 100, minimo 5000 (D4);
    techo = min(espacio libre el dia de entrega, lo que admite la etapa, 27000); techo < 5000 -> None.
    Pienso y etapa salen de validate_pedido(pedido solo con la granja)["info"] (no se reimplementan las etapas);
    sugerencia mixta de 2 lineas (PP-10b) -> None. Reparto: silo con mas espacio primero, sin pasar la capacidad.
    estoque: {silo: kg} de estoque_hoy. brain_api: brain_snapshot(db) (o cualquier Brain API, nunca crea nada)."""
    ahora = ahora or datetime.now()
    if not kg_dia:
        return None, "no elegible: sin consumo (madres o varios lotes)"
    if not estoque or None in estoque.values():
        return None, "sin datos de nivel"
    info = validate_pedido([{"Granja": granja}], brain_api, ahora)["info"]
    if not info or "madres" in info:
        return None, "no elegible: granja de madres o sin etapa"
    if len(info.get("sugerencia") or []) > 1:
        return None, "pedido mixto de dos etapas: lo pide el granjero"
    # espacio libre el dia de entrega: el consumo hasta entonces se reparte por capacidad (como estoque_hoy)
    cap, plazo = info["silos"], plazo_entrega(ahora)
    cap_total = sum(cap.values())
    if cap_total <= 0:
        return None, "sin capacidad"
    libre = {s: max(0, math.floor(c - max(0.0, float(estoque.get(s) or 0) - kg_dia * plazo * c / cap_total)))
             for s, c in cap.items()}
    techo = min(sum(libre.values()), info["hasta_objetivo"], KILOS_MAX_PEDIDO)
    if techo < KILOS_MIN_PEDIDO:
        return None, "no cabe un pedido: solo caben %s kg" % fmt_kg(max(0, math.floor(techo)))
    kilos = min(max(KILOS_MIN_PEDIDO, math.ceil(kg_dia * 7 / 100) * 100), math.floor(techo))
    partes, falta = [], kilos
    for s in sorted(libre, key=lambda s: -libre[s]):
        toma = min(falta, libre[s])
        if toma > 0:
            partes.append({"Kilos": fmt_kg(toma), "Silo": s})
            falta -= toma
    lineas = [{"Pienso": info["pienso_objetivo"], "LineasPienso": partes}]
    v = validate_pedido([{"Granja": granja, "Lineas": lineas}], brain_api, ahora)
    if not v["ok"]:
        return None, "no valida: " + v["problem"]["text"]
    return {"lineas": v["pedido"]["Lineas"], "kilos": kilos}, None


HORARIO = (8, 21)  # D3/§7: solo se avisa al reloj de 08:00 a 21:00 (hora local de Madrid, naive como pp_rules)
TEXTO_MAX = 120  # Recordatorios/ReminderAgent.MAX_TEXT_LENGTH: lo que cabe en la pantalla


MARCA_BOOT = "BOOT confirma"  # el reloj reconoce la alarma de pre-orden por esta marca (watch_network.cpp)


def resumen(lineas):
    """'5000 kg CC-21 silo 5' (varios silos de un pienso: 'silos 2+3'; varias lineas separadas por coma)."""
    partes = []
    for l in lineas:
        silos = [str(lp["Silo"]) for lp in l.get("LineasPienso") or []]
        kg = sum(float(lp["Kilos"]) for lp in l.get("LineasPienso") or [])
        partes.append("%s kg %s silo%s %s" % (fmt_kg(kg), l["Pienso"], "s" if len(silos) > 1 else "", "+".join(silos)))
    return ", ".join(partes)


def _texto(nombre, dias, lineas):
    """'El Encinar: sin pienso en 1 día. Pedido: 5000 kg CC-21 silo 5. BOOT confirma, PWR rechaza.' (<= 120).
    Varios silos de un pienso: 'silos 2+3'. Solo se recorta el nombre: el resumen es lo que el granjero confirma."""
    resto = ": sin pienso en %s. Pedido: %s. %s, PWR rechaza." % (dias_txt(dias), resumen(lineas), MARCA_BOOT)
    return (nombre or "")[:max(0, TEXTO_MAX - len(resto))] + resto


def _sql(db, sql, args=()):
    """Escritura corta: una transaccion por sentencia, nunca abierta durante una llamada a Brain."""
    with sqlite3.connect(db, timeout=5) as con:
        cur = con.execute(sql, args)
    con.close()
    return cur


def verificar(ahora, brain_api, db, quiet=None, solo_granja=None, forzar_ventana=False):
    """Job de alerta (§7): por granja elegible con nivel, calcula estoque/dias/plazo; fuera de 08-21 (Madrid),
    con pedido en camino (I9) o con fila en alerta(dia, granja) no alerta. Si debe_alertar: pre-orden
    reserva alerta (I7) ANTES de tocar pre-ordenes, pre-orden (reusa la pendiente si aun valida), create_reminder;
    error claro (o timeout que list_reminders confirma) -> borra la reserva; timeout sin confirmar -> la deja.
    brain_api: {"create_reminder", "list_reminders"} (app.py); quiet(): espera la ventana de silencio antes
    de Brain (el colector; "Verificar ahora" no la pasa). PREVISION_OFF=1 lo apaga.
    solo_granja: solo esa granja; forzar_ventana: ignora 08-21 (los dos solo para disparar_prueba, §9).
    Devuelve [{"granja", "nombre", "estado", "motivo", "dias_hasta_vacio", "plazo", "preorden_id", "reminder_id"}].
    Nunca crea pedidos."""
    if os.environ.get("PREVISION_OFF") == "1":
        return []
    dia = ahora.strftime("%Y-%m-%d")
    snap, out = brain_snapshot(db), []
    for g in granjas(db, hoy=ahora.date()):
        if solo_granja is not None and g["granja"] != solo_granja:
            continue
        r = {"granja": g["granja"], "nombre": g["nombre"], "estado": "ok", "motivo": None, "dias_hasta_vacio": None,
             "plazo": None, "preorden_id": None, "reminder_id": None}
        out.append(r)
        try:  # una granja con datos raros nunca para las demas
            kg_dia, puntos = consumo_diario(g), ultimos_puntos(g["granja"], db)
            if not kg_dia:
                r.update(estado="no elegible", motivo="sin consumo (madres, varios lotes o sin lote)")
                continue
            if not puntos:
                r.update(estado="sin datos", motivo="sin capacidad")
                continue
            if any(p["ts"] is None for p in puntos):
                r["estado"] = "sin datos"
                continue
            entregas = entregas_reloj(g["granja"], db, g["pedidos"])
            estoque = estoque_hoy(puntos, entregas, kg_dia, ahora)
            dias, plazo = dias_hasta_vacio(sum(estoque.values()), kg_dia), plazo_entrega(ahora)
            r.update(dias_hasta_vacio=round(dias, 1), plazo=plazo)
            if not debe_alertar(dias, plazo):
                continue
            r["estado"] = "alerta"
            if not forzar_ventana and not HORARIO[0] <= ahora.hour < HORARIO[1]:
                r["motivo"] = "fuera de horario"
                continue
            if en_transito(g["granja"], entregas, ahora, db):
                r.update(estado="en camino", motivo="hay un pedido en camino")
                continue
            if _rows("SELECT 1 FROM alerta WHERE dia = ? AND granja = ?", (dia, g["granja"]), db):
                r["motivo"] = "ya avisada hoy"
                continue
            pre, motivo = preorden_motivo(g["granja"], estoque, kg_dia, snap, ahora)
            if pre is None:
                r["motivo"] = motivo
                continue
            try:  # I7: la fila se reserva ANTES de tocar pre-ordenes y de Brain; si ya existe, otro proceso aviso
                _sql(db, "INSERT INTO alerta (dia, granja, ts) VALUES (?,?,?)", (dia, g["granja"], ahora.timestamp()))
            except sqlite3.IntegrityError:
                r["motivo"] = "ya avisada hoy"
                continue
            # reusa la pendiente si aun valida (el agente ya la puede estar ofreciendo); si no, caducada y una nueva
            vieja = _rows("SELECT id, lineas FROM preorden WHERE granja = ? AND estado = 'pendiente' ORDER BY ts DESC "
                          "LIMIT 1", (g["granja"],), db)
            lineas = pre["lineas"]
            if vieja and validate_pedido([{"Granja": g["granja"], "Lineas": json.loads(vieja[0]["lineas"])}],
                                         snap, ahora)["ok"]:
                pid, lineas = vieja[0]["id"], json.loads(vieja[0]["lineas"])
                _sql(db, "UPDATE preorden SET dias_hasta_vacio = ?, fecha_entrega = ? WHERE id = ?",
                     (dias, fecha_entrega(ahora), pid))
            else:
                _sql(db, "UPDATE preorden SET estado = 'caducada' WHERE granja = ? AND estado = 'pendiente'", (g["granja"],))
                pid = _sql(db, "INSERT INTO preorden (ts, granja, lineas, kilos, dias_hasta_vacio, fecha_entrega, estado) "
                               "VALUES (?,?,?,?,?,?,'pendiente')", (ahora.timestamp(), g["granja"], json.dumps(pre["lineas"]),
                                                                    pre["kilos"], dias, fecha_entrega(ahora))).lastrowid
            r["preorden_id"] = pid
            _sql(db, "UPDATE alerta SET preorden_id = ? WHERE dia = ? AND granja = ?", (pid, dia, g["granja"]))
            rid = _recordatorio(brain_api, quiet, _texto(g["nombre"], dias, lineas),
                                (ahora + timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M"), pid, r)
            if rid is False:  # Brain fallo seguro: sin reserva, se reintenta en el proximo ciclo con la misma pre-orden
                _sql(db, "DELETE FROM alerta WHERE dia = ? AND granja = ?", (dia, g["granja"]))
                continue
            if r["estado"] == "error":  # timeout sin confirmar: la reserva queda (reminder_id NULL), hoy no se reenvia
                continue
            r["reminder_id"] = rid
            _sql(db, "UPDATE alerta SET reminder_id = ? WHERE dia = ? AND granja = ?", (rid, dia, g["granja"]))
            _sql(db, "UPDATE preorden SET reminder_id = ? WHERE id = ?", (rid, pid))
            r["motivo"] = "recordatorio enviado"
        except Exception:
            log.warning("prevision: verificar fallo en la granja %s", g["granja"], exc_info=True)
            r.update(estado="error", motivo="error al calcular la previsión")
    return out


def disparar_prueba(granja, ahora, brain_api, db):
    """Boton "Enviar alerta de prueba" del panel (§9, demo): deja la granja con ~1 dia de pienso (puntos manuales
    kg_dia * 1.0 repartidos por capacidad, nunca > capacidad), borra la fila alerta de hoy (override de I7 SOLO
    aqui) y corre verificar para esa granja ignorando la ventana 08-21. I9 sigue bloqueando (estado "en camino").
    Reusa la pre-orden pendiente si aun valida. Devuelve el resultado de verificar de esa granja, o None si la
    granja no existe, no es elegible (motivo_no_elegible) o PREVISION_OFF=1. Nunca crea pedidos."""
    g = next((f for f in granjas(db, hoy=ahora.date()) if f["granja"] == granja), None)
    if g is None or motivo_no_elegible(g) or os.environ.get("PREVISION_OFF") == "1":
        return None
    kg_dia, puntos = consumo_diario(g), ultimos_puntos(granja, db)
    cap_total = sum(float(p["capacidad"]) for p in puntos)
    with sqlite3.connect(db, timeout=5) as con:  # sin silos con capacidad no escribe nada: verificar lo reporta
        con.executemany("INSERT INTO silo_nivel (ts, granja, silo, kg, origen) VALUES (?,?,?,?, 'manual')",
                        [(ahora.timestamp(), granja, p["silo"],
                          min(float(p["capacidad"]), kg_dia * float(p["capacidad"]) / cap_total)) for p in puntos])
        con.execute("DELETE FROM alerta WHERE dia = ? AND granja = ?", (ahora.strftime("%Y-%m-%d"), granja))
    con.close()
    return verificar(ahora, brain_api, db, solo_granja=granja, forzar_ventana=True)[0]


def _recordatorio(brain_api, quiet, texto, scheduled_at, pid, r):
    """reminder_id (o None si Brain no lo devuelve) o False si seguro que no se creo.
    Timeout: puede haberse creado; se busca en list_reminders por metadata.preorden. Solo si la lista confirma que
    no esta -> False; si la lista tambien falla -> None con estado "error" (mejor sin duplicado que reintentar hoy).
    El detalle del error va al log, nunca al resultado (que el panel muestra)."""
    if quiet:
        quiet()
    try:
        res = brain_api["create_reminder"](texto, scheduled_at, "tono2",
                                           metadata={"tipo": "prevision", "preorden": pid})
        return ((res or {}).get("reminder") or {}).get("reminder_id")
    except (requests.Timeout, requests.ConnectionError):  # la conexion cae tras enviar: puede haberse creado
        try:
            lista = brain_api["list_reminders"](include_closed=True, limit=200)["reminders"]
        except Exception:
            log.warning("prevision: timeout en create_reminder y list_reminders fallo (preorden %s)", pid, exc_info=True)
            r.update(estado="error", motivo="Brain no respondió a tiempo: no se reintenta hoy")
            return None
        hecho = next((x for x in lista if str((x.get("metadata") or {}).get("preorden")) == str(pid)), None)
        if hecho:
            return hecho.get("reminder_id")
        r.update(estado="error", motivo="Brain no respondió a tiempo")
    except Exception:
        log.warning("prevision: create_reminder fallo (preorden %s)", pid, exc_info=True)
        r.update(estado="error", motivo="Brain falló")
    return False


def preorden_pendiente(db, granja=None, ahora=None, pedidos=None):
    """La pre-orden pendiente mas urgente (menor dias_hasta_vacio) o None; con granja, solo de esa granja (BI).
    Nunca la de una granja con pedido en camino (I9, en_transito): seria un pedido doble.
    pedidos: insights.pedidos_reloj ya cargados (el BI), para no releer turns.

    Contrato congelado (§8): {"id", "granja", "nombre", "lineas", "kilos", "dias_hasta_vacio"}."""
    ahora = ahora or datetime.now()
    for r in _rows("SELECT p.id, p.granja, f.nombre, p.lineas, p.kilos, p.dias_hasta_vacio FROM preorden p "
              "LEFT JOIN farms f ON f.granja = p.granja WHERE p.estado = 'pendiente' AND (? IS NULL OR p.granja = ?) "
              "ORDER BY p.dias_hasta_vacio IS NULL, p.dias_hasta_vacio, p.ts DESC", (granja, granja), db):
        if not en_transito(r["granja"], entregas_reloj(r["granja"], db, pedidos), ahora, db):
            return dict(r, lineas=json.loads(r["lineas"]))
    return None


def preorden_marcar(db, id, estado, pedido_id=None, granja=None):
    """Cambia el estado de una pre-orden pendiente (y guarda pedido_id si viene); con granja, solo si es de esa granja.
    id/granja llegan del estado del cliente (/agent): nunca se reabre ni se cambia una ya cerrada. True si cambio."""
    if estado not in ESTADOS:
        raise ValueError("estado invalido: %r" % (estado,))
    with sqlite3.connect(db, timeout=5) as con:
        cur = con.execute("UPDATE preorden SET estado = ?, pedido_id = COALESCE(?, pedido_id) WHERE id = ? "
                          "AND estado = 'pendiente' AND (? IS NULL OR granja = ?)",
                          (estado, None if pedido_id is None else str(pedido_id), id, granja, granja))
    con.close()
    return cur.rowcount > 0
