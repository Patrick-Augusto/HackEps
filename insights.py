"""Insights hibridos: datos vivos de Brain (lotes, programa) + SQLite local del UNO Q (clima, pedidos del reloj).

Lo usan el agente PedidoPienso (voz) y el panel, asi los numeros nunca difieren.
Sin SQLite (p. ej. en el portatil) clima() y pedidos_reloj() devuelven [] y el agente lo dice.
"""
import json
import math
import os
import sqlite3
from datetime import date, datetime

DB = os.environ.get("HACKEPS_DB", os.path.expanduser("~/hackeps-data/hackeps.db"))
CALOR_C = 30  # ponytail: umbral fijo de estres termico del cerdo; ajustarlo con el veterinario

# Localidad de Brain (provincia) -> capital, para Open-Meteo.
COORDS = {
    "BARCELONA": (41.39, 2.17), "CASTELLON": (39.99, -0.05), "GIRONA": (41.98, 2.82),
    "HUESCA": (42.14, -0.41), "LLEIDA": (41.62, 0.62), "NAVARRA": (42.81, -1.64),
    "SEGOVIA": (40.95, -4.12), "TARRAGONA": (41.12, 1.25), "TERUEL": (40.34, -1.11),
    "TOLEDO": (39.86, -4.03), "VALENCIA": (39.47, -0.38), "ZARAGOZA": (41.65, -0.89),
}


def _rows(sql, args=(), db=None):
    db = db or DB
    if not os.path.exists(db):
        return []
    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args)]
    except sqlite3.OperationalError:  # tabla aun no creada
        return []
    finally:
        con.close()


def lote(lots, rows, hoy=None):
    """Lotes activos + programa de Brain -> animales, dias, consumo y estimacion de la etapa actual.

    El historico de Brain no cambia (Real fijo), asi que la velocidad sale de Real total / dias desde la
    entrada del lote: es una media, por eso se presenta siempre como estimada. None sin lote activo."""
    hoy = hoy or date.today()
    activos = [l for l in lots or [] if l.get("Estado") is True]
    if not activos:
        return None
    dias = max((hoy - date.fromisoformat(str(l["FechaEntrada"])[:10])).days for l in activos)
    out = {"lotes": [l["Lote"] for l in activos], "animales": sum(int(l["Cantidad"]) for l in activos), "dias": dias}
    etapas = sorted((r for r in rows or [] if r.get("Real") is not None and r.get("Etapa") is not None),
                    key=lambda r: float(r["Etapa"]))
    total = sum(float(r["Real"]) for r in etapas)
    if not total or dias <= 0:
        return out  # madres: Brain no da consumo
    con_real = [i for i, r in enumerate(etapas) if float(r["Real"]) > 0]
    actual = etapas[con_real[-1]]
    siguiente = etapas[con_real[-1] + 1]["Pienso"] if con_real[-1] + 1 < len(etapas) else None
    pendiente = max(0.0, float(actual["Prevista"]) - float(actual["Real"]))
    out.update(total=total, kg_animal=total / out["animales"], etapa=int(float(actual["Etapa"])),
               pienso=actual["Pienso"], pendiente=pendiente, siguiente=siguiente, dias_etapa=None)
    if len(activos) == 1:  # con varios lotes no se sabe desde cuándo come cada uno: sin estimación
        out["kg_dia"] = total / dias
        out["dias_etapa"] = math.ceil(pendiente / out["kg_dia"])
    return out


def clima(localidad, db=None):
    """Proximos dias guardados por el colector: [{"fecha", "tmax", "tmin"}]."""
    return _rows("SELECT fecha, tmax, tmin FROM aux_clima WHERE localidad = ? AND fecha >= ? ORDER BY fecha LIMIT 3",
                 (str(localidad or "").upper(), date.today().isoformat()), db)


def calor(dias):
    return next((d for d in dias if d["tmax"] is not None and d["tmax"] >= CALOR_C), None)


def pedidos_reloj(granja=None, db=None):
    """Pedidos creados desde el reloj, del log de turnos (Brain no permite listarlos). Mas recientes primero.
    Solo turnos finales (delete_conversation=1): el fallo parcial deja la conversacion abierta y repetiria ids.
    Sin repetir pedido_id (el reintento "Creados: ..." y el anuncio final traen los mismos). "entregas": por
    pedido creado (solo Pedido[:len(Creados)]), {"pedido_id", "granja", "fecha_entrega" YYYYMMDD, "silos": {silo: kg}}."""
    out, vistos = [], set()
    for t in _rows("SELECT ts, reply, state_json FROM turns WHERE delete_conversation = 1 AND state_json LIKE '%\"Creados\"%' ORDER BY ts DESC", db=db):
        parms = (json.loads(t["state_json"] or "{}") or {}).get("ModelParms") or {}
        creados = [c for c in parms.get("Creados") or [] if str(c.get("pedido_id")) not in vistos]
        if not creados or not t["reply"]:
            continue
        pedido = parms.get("Pedido") or [{}]
        nuevos = [(c, p) for c, p in zip(parms["Creados"], pedido) if c in creados]
        g = (pedido[0] or {}).get("Granja", "-")
        if granja and g != granja:
            continue
        vistos.update(str(c.get("pedido_id")) for c in creados)
        entregas = [{"pedido_id": c.get("pedido_id"), "granja": (p or {}).get("Granja", g),
                     "fecha_entrega": str((p or {}).get("FechaPedido") or ""), "silos": _kg_por_silo(p)}
                    for c, p in nuevos]
        out.append({"ts": t["ts"], "ids": ", ".join(str(c.get("pedido_id")) for c in creados),
                    "kilos": sum(float(c.get("kilos_totales") or 0) for c in creados), "granja": g,
                    "piensos": sorted({l.get("Pienso") for p in pedido for l in (p or {}).get("Lineas") or []} - {None}),
                    "reply": t["reply"], "entregas": entregas})
    return out


def _kg_por_silo(pedido):
    silos = {}
    for l in (pedido or {}).get("Lineas") or []:
        for parte in l.get("LineasPienso") or []:
            silos[str(parte.get("Silo"))] = silos.get(str(parte.get("Silo")), 0.0) + float(parte.get("Kilos") or 0)
    return silos


def fecha_corta(ts):
    return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")


def granjas(db=None, granja=None, hoy=None):
    """Snapshot de Brain en SQLite (colector) cruzado con clima y pedidos del reloj: un dict por granja.

    Lo usan el panel interno y el del granjero; la pagina no llama a Brain en cada visita."""
    db = db or DB
    where, args = (" WHERE granja = ?", (granja,)) if granja else ("", ())
    lots, prog = _rows("SELECT * FROM lots" + where, args, db), _rows("SELECT * FROM program" + where, args, db)
    silos = _rows("SELECT * FROM silos" + where, args, db)
    todos, out = pedidos_reloj(granja, db), []  # una lectura de turns para todas las granjas
    for f in _rows("SELECT * FROM farms" + where + " ORDER BY granja", args, db):
        g = f["granja"]
        p_rows = [p for p in prog if p["granja"] == g]
        info = lote([{"Lote": l["lote"], "Cantidad": l["cantidad"], "Estado": bool(l["activo"]),
                      "FechaEntrada": l["fecha_entrada"]} for l in lots if l["granja"] == g],
                    [{"Etapa": p["etapa"], "Pienso": p["pienso"], "Prevista": p["prevista"], "Real": p["real"]}
                     for p in p_rows], hoy)
        real = sum(p["real"] or 0 for p in p_rows)
        dias = clima(f["localidad"], db)
        caliente = calor(dias)
        avisos = (["No vigente con consumo"] if not f["vigente"] and real else []) + \
                 (["Consumo sin lote activo"] if real and not info else []) + \
                 (["Calor {:.0f} °C el {}".format(caliente["tmax"], caliente["fecha"][8:] + "/" + caliente["fecha"][5:7])]
                  if caliente else [])
        pedidos = [p for p in todos if p["granja"] == g]
        out.append(dict(f, info=info, clima=dias, pedidos=pedidos, pedido=pedidos[0] if pedidos else None, avisos=avisos,
                        programa=p_rows, silos=[s for s in silos if s["granja"] == g]))
    return out


def snapshot_ts(db=None):
    r = _rows("SELECT MAX(ts) AS ts FROM collector_runs WHERE ok = 1", db=db)
    return r[0]["ts"] if r else None
