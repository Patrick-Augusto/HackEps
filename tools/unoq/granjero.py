"""BI del granjero en la URL pública (ngrok / lhr.life): /granja/ sirve el app React (tools/unoq/bi/dist),
/granja/api/bi le da los datos cruzados.

serve.py lo monta en la misma app Flask que /agent (el plan gratis de ngrok da un solo túnel).
Solo lectura y solo datos de granja, desde el SQLite del colector: no llama a Brain en cada visita.
Conversaciones y logs siguen en el panel interno (dashboard.py, solo red local).
"""
import logging
import os
import sys
from datetime import datetime, timedelta

from flask import Blueprint, abort, jsonify, redirect, send_from_directory

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import insights  # noqa: E402
import prevision  # noqa: E402
from PedidoPienso.pp_rules import KILOS_MAX_PEDIDO, KILOS_MIN_PEDIDO  # noqa: E402

DB = os.environ.get("HACKEPS_DB", os.path.expanduser("~/hackeps-data/hackeps.db"))
DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bi", "dist")

granjero = Blueprint("granjero", __name__)
log = logging.getLogger(__name__)


def _programa(g):
    """Etapas de engorde con la franja permitida (mismos Desvio/DesvioInf que valida el agente)."""
    out = []
    for p in sorted((p for p in g["programa"] if p["etapa"] is not None), key=lambda p: float(p["etapa"])):
        prevista, real = p["prevista"] or 0, p["real"] or 0
        out.append({"granja": g["granja"], "etapa": int(float(p["etapa"])), "pienso": p["pienso"],
                    "descripcion": p["descripcion"], "prevista": prevista, "real": real,
                    "min": round(prevista * (1 - (p["desvio_inf"] or 0) / 100)),
                    "max": round(prevista * (1 + (p["desvio"] or 0) / 100))})
    return out


PREVISION = ("kg_dia", "estoque", "dias_hasta_vacio", "plazo", "alerta", "serie_14d", "preorden", "motivo")


def _prevision(g, ahora):
    """Pienso en los silos (SDD_PREVISION §9): lista cerrada PREVISION, nunca filas del SQLite (I8).
    motivo: None si hay prevision; "sin datos" sin nivel del panel; "no elegible: ..." fuera de D5."""
    out = dict.fromkeys(PREVISION, None)
    out["motivo"] = prevision.motivo_no_elegible(g)
    if out["motivo"]:
        return out
    kg_dia = prevision.consumo_diario(g)
    puntos, entregas = prevision.ultimos_puntos(g["granja"], DB), prevision.entregas_reloj(g["granja"], DB, g["pedidos"])
    estoque = prevision.estoque_hoy(puntos, entregas, kg_dia, ahora) if puntos else {}
    if not estoque or None in estoque.values():
        return dict(out, motivo="sin datos")
    total, plazo = sum(estoque.values()), prevision.plazo_entrega(ahora)
    dias = prevision.dias_hasta_vacio(total, kg_dia)
    # I9: con un pedido en camino no hay alerta ni pre-orden (como verificar y el agente)
    alerta = prevision.debe_alertar(dias, plazo) and not prevision.en_transito(g["granja"], entregas, ahora, DB)
    # La pendiente guardada es la que ofrece el agente en el reloj; sin ella, la que prepararia el job (P2) en alerta.
    pre = alerta and (prevision.preorden_pendiente(DB, g["granja"], ahora, g["pedidos"]) or
                      prevision.preorden(g["granja"], estoque, kg_dia, prevision.brain_snapshot(DB), ahora))
    futuras = [e for e in entregas if e["fecha_entrega"] > ahora.strftime("%Y%m%d")]
    return dict(out, kg_dia=round(kg_dia, 1), estoque=round(total), dias_hasta_vacio=round(dias, 1), plazo=plazo,
                alerta=alerta, serie_14d=prevision.serie_14d(total, kg_dia, futuras, ahora),
                preorden={"kilos": pre["kilos"], "pienso": pre["lineas"][0]["Pienso"]} if pre else None)


def _cabe(g, actual, hoy):
    """Lo que admite hoy un pedido del pienso actual (None si no aplica): tope de la etapa (engorde) y capacidad de
    los silos que llevan ese pienso (engorde: todos; madres: los que tienen programa), menos los kilos de los
    pedidos del reloj que aun no han llegado a esos silos."""
    if actual:
        silos, tope = {s["silo"] for s in g["silos"]}, actual["max"] - actual["real"]
    elif g["tipo"] == "MADRES":
        silos, tope = {p["silo"] for p in g["programa"] if p["silo"]}, None
    else:
        return None
    capacidad = sum(s["capacidad"] or 0 for s in g["silos"] if s["silo"] in silos)
    llega = sum(kg for e in prevision.entregas_reloj(g["granja"], pedidos=g["pedidos"])
                if e["fecha_entrega"] > hoy.strftime("%Y%m%d") for s, kg in e["silos"].items() if s in silos)
    return max(0, (capacidad if tope is None else min(tope, capacidad)) - llega)


def bi(hoy=None, ahora=None):
    """Todo cruzado por granja: lote x programa (Brain) x silos x clima x pedidos del reloj (SQLite)."""
    ahora = ahora or datetime.now()
    hoy = hoy or ahora.date()
    granjas, programa, silos, clima, pedidos = [], [], [], {}, []
    for g in insights.granjas(DB):
        info, etapas = g["info"] or {}, _programa(g)
        actual = next((e for e in etapas if e["etapa"] == info.get("etapa")), None)
        capacidad = sum(s["capacidad"] or 0 for s in g["silos"])
        cabe = _cabe(g, actual, hoy)
        try:  # una granja con datos raros nunca tumba el BI
            prev = _prevision(g, ahora)
        except Exception:
            log.warning("granjero: prevision fallo en la granja %s", g["granja"], exc_info=True)
            prev = dict(dict.fromkeys(PREVISION), motivo="sin datos")
        granjas.append({
            "granja": g["granja"], "nombre": g["nombre"], "tipo": g["tipo"], "localidad": g["localidad"],
            "vigente": bool(g["vigente"]), "lotes": info.get("lotes", []), "animales": info.get("animales", 0),
            "dias_lote": info.get("dias"), "real": sum(e["real"] for e in etapas),
            "prevista": sum(e["prevista"] for e in etapas), "kg_animal": info.get("kg_animal"),
            "kg_dia": info.get("kg_dia"), "etapa": info.get("etapa"), "pienso": info.get("pienso"),
            "pendiente": info.get("pendiente"), "siguiente": info.get("siguiente"),
            "dias_etapa": info.get("dias_etapa"),
            "fecha_etapa": (hoy + timedelta(days=info["dias_etapa"])).isoformat() if info.get("dias_etapa") else None,
            "cabe": cabe, "puede_pedir": cabe is not None and cabe >= KILOS_MIN_PEDIDO,
            "capacidad_silos": capacidad, "silos": len(g["silos"]),
            "tmax": max((d["tmax"] for d in g["clima"] if d["tmax"] is not None), default=None),  # Open-Meteo puede dar null
            "pedidos_kg": sum(p["kilos"] for p in g["pedidos"]), "pedidos": len(g["pedidos"]),
            "avisos": g["avisos"], "prevision": prev,
        })
        programa += etapas
        piensos = {}
        for p in g["programa"]:
            if p["silo"]:
                piensos.setdefault(p["silo"], []).append(p["pienso"])
        silos += [{"granja": g["granja"], "silo": s["silo"], "capacidad": s["capacidad"],
                   "piensos": piensos.get(s["silo"], [])} for s in g["silos"]]
        clima[g["localidad"]] = g["clima"]
        # Lista cerrada de campos: el resto de la fila (p. ej. "reply", texto del agente) no sale a la URL pública.
        pedidos += [{"ts": p["ts"], "fecha": datetime.fromtimestamp(p["ts"]).strftime("%Y-%m-%d %H:%M"),
                     "granja": p["granja"], "ids": p["ids"], "kilos": p["kilos"], "piensos": p["piensos"]}
                    for p in g["pedidos"]]
    ts = insights.snapshot_ts(DB)
    return {"actualizado": datetime.fromtimestamp(ts).strftime("%d/%m %H:%M") if ts else None,
            "hoy": hoy.isoformat(), "calor_c": insights.CALOR_C, "min_pedido": KILOS_MIN_PEDIDO,
            "max_pedido": KILOS_MAX_PEDIDO, "granjas": granjas, "programa": programa, "silos": silos,
            "clima": [dict(d, localidad=l) for l, dias in clima.items() for d in dias],
            "pedidos": sorted(pedidos, key=lambda p: -p["ts"])}


@granjero.route("/")
def inicio():
    return redirect("granja/")


@granjero.route("/granja")
def granja_sin_barra():
    return redirect("granja/")  # el app usa rutas relativas: necesita la barra final


@granjero.route("/granja/api/bi")
def api_bi():
    return jsonify(bi())


@granjero.route("/granja/", defaults={"path": "index.html"})
@granjero.route("/granja/<path:path>")
def app_bi(path):
    if not os.path.exists(os.path.join(DIST, "index.html")):
        abort(503, "BI sin compilar: cd tools/unoq/bi && npm ci && npm run build")
    return send_from_directory(DIST, path)
