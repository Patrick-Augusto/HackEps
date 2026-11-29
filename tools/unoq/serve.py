"""Runs app.py unchanged, plus a SQLite log of every /agent turn for the dashboard.

Same startup as `python app.py` (register with Brain, then serve). On top of it:
- times each /agent request and the LLM call inside it,
- stores what the LLM proposed next to what Python decided (Estado),
- never lets a logging failure touch the reply sent to the watch.
Usage: .venv/bin/python tools/unoq/serve.py   (DB path: $HACKEPS_DB)
"""
import copy
import hmac
import json
import os
import sqlite3
import sys
import threading
import time

from flask import g, request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import app  # noqa: E402  (app.py stays untouched; we only wrap it)
import insights  # noqa: E402
import prevision  # noqa: E402
from PedidoPienso.pp_rules import flatten_lines, fmt_kg, validate_pedido  # noqa: E402
from tools.unoq import leds  # noqa: E402
from tools.unoq.granjero import granjero  # noqa: E402

DB = os.environ.get("HACKEPS_DB", os.path.expanduser("~/hackeps-data/hackeps.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
  ts REAL NOT NULL,            -- unix seconds, request start
  agent TEXT,
  user_text TEXT,
  llm_estado TEXT,             -- Estado the LLM proposed
  estado TEXT,                 -- Estado after Python validation
  reply TEXT,
  status INTEGER,              -- HTTP status returned to Brain
  latency_ms INTEGER,          -- whole /agent request
  llm_ms INTEGER,              -- LLM call via Brain (NULL if none)
  llm_error TEXT,
  delete_conversation INTEGER,
  state_json TEXT              -- full agent_state sent back (Pedido, Creados, Reminder...)
);
CREATE INDEX IF NOT EXISTS turns_ts ON turns(ts);
"""


def connect():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB, timeout=5)
    con.execute("PRAGMA journal_mode=WAL")  # Grafana reads while we write
    return con


with connect() as _con:
    _con.executescript(SCHEMA)

_call_llm_json = app.call_llm_json


def timed_call_llm_json(*args, **kwargs):
    start = time.monotonic()
    try:
        result = _call_llm_json(*args, **kwargs)
        g.llm_estado = ((result or {}).get("ModelParms") or {}).get("Estado")
        return result
    except Exception as error:
        g.llm_error = repr(error)[:300]
        app.logger.error("LLM call failed: %s", g.llm_error)
        # Empty proposal: both validators keep the previous state and ask again, instead of app.py's
        # 500 that shows the upstream host on the watch.
        return {}  # no ModelParms: agents keep prevState and ask to repeat
    finally:
        g.llm_ms = int((time.monotonic() - start) * 1000)


app.call_llm_json = timed_call_llm_json  # run_llm_agent looks it up on the module

_pp_brain_api = app.build_pedido_pienso_brain_api


CACHE_TTL = 30
_CACHED = ("get_farms", "get_farm", "get_farm_lots", "get_farm_silos", "get_farm_program", "get_piensos")
_cache = {}
_cache_lock = threading.Lock()


def _cached(name, fn):
    def wrapper(*args, **kwargs):
        key = (name, args, tuple(sorted(kwargs.items())))
        with _cache_lock:
            hit = _cache.get(key)
            if hit and time.monotonic() - hit[0] < CACHE_TTL:
                return copy.deepcopy(hit[1])
        value = fn(*args, **kwargs)  # errors propagate and are never cached
        with _cache_lock:
            _cache[key] = (time.monotonic(), copy.deepcopy(value))
        return value
    return wrapper


def pp_brain_api_with_local_data():
    """Brain helpers plus the board's SQLite data (watch orders, weather, pre-orders) for the hybrid info states."""
    api = _pp_brain_api()
    # ponytail: 30 s TTL, unbounded dict (few farms), no per-key lock; a stampede costs a duplicate GET.
    for name in _CACHED:
        if name in api:
            api[name] = _cached(name, api[name])
    create = api["create_pedido"]

    def create_and_invalidate(*args, **kwargs):  # silos/program change after an order
        try:
            return create(*args, **kwargs)
        finally:
            with _cache_lock:
                _cache.clear()
    api["create_pedido"] = create_and_invalidate
    api["watch_orders"] = lambda granja=None: insights.pedidos_reloj(granja, DB)
    api["weather"] = lambda localidad: insights.clima(localidad, DB)
    api["preorden_pendiente"] = lambda granja=None: prevision.preorden_pendiente(DB, granja)
    api["preorden_marcar"] = lambda id, estado, pedido_id=None, granja=None: prevision.preorden_marcar(
        DB, id, estado, pedido_id, granja)
    return api


app.build_pedido_pienso_brain_api = pp_brain_api_with_local_data
app.app.register_blueprint(granjero)  # /granja: the farmer's page on the same public ngrok URL


_preorden_lock = threading.Lock()  # ponytail: one global lock; a double BOOT press must never create two orders


def _preorden_msg(pedido_id, pre):
    piensos = ", ".join(dict.fromkeys(l["Pienso"] for l in json.loads(pre["lineas"])))
    return "Pedido %s creado: %s kg %s" % (pedido_id, fmt_kg(pre["kilos"]), piensos)


@app.app.route("/watch/preorden", methods=["POST"])
def watch_preorden():
    """BOOT twice on the pre-order alarm (docs/SDD_PREVISION.md §8): the watch talks to us directly, Brain has no
    "confirm pre-order" endpoint. {"reminder_id", "accion": "confirmar"|"rechazar"} + X-Preorden-Token."""
    token = os.environ.get("HACKEPS_WATCH_TOKEN", "")
    sent = request.headers.get("X-Preorden-Token", "")
    if not token or not hmac.compare_digest(sent.encode(), token.encode()):  # fail closed: unset token -> 403
        return {"ok": False, "mensaje": "No autorizado"}, 403
    body = request.get_json(silent=True) or {}
    rid, accion = str(body.get("reminder_id") or ""), body.get("accion")
    if not rid or accion not in ("confirmar", "rechazar"):
        return {"ok": False, "mensaje": "Petición no válida"}, 400
    with _preorden_lock:
        filas = insights._rows("SELECT p.* FROM alerta a JOIN preorden p ON p.id = a.preorden_id "
                               "WHERE a.reminder_id = ? ORDER BY a.ts DESC LIMIT 1", (rid,), DB)
        if not filas:
            return {"ok": False, "mensaje": "No encuentro ese pedido"}, 404
        pre = filas[0]
        if accion == "rechazar":
            if pre["estado"] == "descartada" or prevision.preorden_marcar(DB, pre["id"], "descartada", None, pre["granja"]):
                return {"ok": True, "mensaje": "Pedido descartado"}
            return {"ok": False, "mensaje": "Ese pedido ya no está pendiente"}, 409
        if pre["estado"] == "aceptada" and pre["pedido_id"]:  # idempotent: never create twice
            return {"ok": True, "mensaje": _preorden_msg(pre["pedido_id"], pre)}
        if pre["estado"] != "pendiente":
            return {"ok": False, "mensaje": "Ese pedido ya no está pendiente"}, 409
        return _confirmar_preorden(pre)


def _confirmar_preorden(pre):
    t0 = time.time()
    api = app.build_pedido_pienso_brain_api()
    v = validate_pedido([{"Granja": pre["granja"], "Lineas": json.loads(pre["lineas"])}], api)
    if not v["ok"] and v["problem"]["code"] == "BRAIN_ERROR":
        app.logger.error("watch preorden %s: Brain failed validating: %s", pre["id"], v["problem"]["text"])
        return {"ok": False, "mensaje": "No se pudo confirmar. Inténtalo por voz."}, 502
    if not v["ok"]:
        prevision.preorden_marcar(DB, pre["id"], "caducada", None, pre["granja"])
        return {"ok": False, "mensaje": v["problem"]["text"]}, 409
    pedido = v["pedido"]  # ponytail: one order; a pre-order never passes 27000 kg (KILOS_MAX_PEDIDO), so no split
    try:
        res = api["create_pedido"](granja=pedido["Granja"], fecha_pedido=pedido["FechaPedido"],
                                   lote_granja=pedido["LoteGranja"], lines=flatten_lines(pedido),
                                   metadata={"source": "watch-boot", "preorden": pre["id"]},
                                   observaciones=pedido.get("Observaciones", ""))
        creado = (res or {}).get("pedido") or {}
        if creado.get("pedido_id") is None:
            raise ValueError("brain no devolvio pedido_id")
    except Exception:
        app.logger.exception("watch preorden %s: create_pedido failed", pre["id"])
        return {"ok": False, "mensaje": "No se pudo confirmar. Inténtalo por voz."}, 502
    pid = creado["pedido_id"]
    prevision.preorden_marcar(DB, pre["id"], "aceptada", pid, pre["granja"])
    mensaje = _preorden_msg(pid, pre)
    state = {"ModelName": "PedidoPienso", "Message_text": mensaje, "Message_voice": "Pedido creado.",
             "ModelParms": {"Estado": "PP_CREATE", "Validado": "Si", "Pedido": [pedido], "PreordenId": pre["id"],
                            "Creados": [{"pedido_id": pid, "kilos_totales": creado.get("kilos_totales")}],
                            "PedidoId": pid}}
    try:  # same row log_turn writes: watch-order history, the BI and the I9 in-transit check read it
        with connect() as con:
            con.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (t0, "PedidoPienso", "[BOOT] confirmar pre-orden", None, "PP_CREATE", mensaje, 200,
                         int((time.time() - t0) * 1000), None, None, 1, json.dumps(state, ensure_ascii=False)))
    except Exception:
        app.logger.exception("watch preorden %s: turn log failed (order %s created)", pre["id"], pid)
    try:
        leds.finished(200, "PP_CREATE", True, None)  # ORDER animation
    except Exception:
        pass  # LEDs are decoration
    return {"ok": True, "mensaje": mensaje}


LOCAL_ADDRS = ("127.0.0.1", "::1")


@app.app.before_request
def register_only_local():
    # /register re-points Brain at this host; ngrok always adds X-Forwarded-For, so tunnel traffic is refused.
    if request.path == "/register" and (request.remote_addr not in LOCAL_ADDRS
                                        or request.headers.get("X-Forwarded-For")):
        return {"error": "forbidden"}, 403


@app.app.before_request
def start_timer():
    g.t0 = time.time()
    if request.path == "/agent":
        leds.thinking()


@app.app.after_request
def log_turn(response):
    if request.path != "/agent":
        return response
    try:
        payload = request.get_json(silent=True) or {}
        body = response.get_json(silent=True) or {}
        parms = (body.get("agent_state") or {}).get("ModelParms") or {}
        leds.finished(response.status_code, parms.get("Estado"), body.get("delete_conversation"), g.get("llm_error"))
        with connect() as con:
            con.execute(
                "INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    g.t0,
                    payload.get("selected_agent"),
                    payload.get("user_text"),
                    g.get("llm_estado"),
                    parms.get("Estado"),
                    body.get("reply"),
                    response.status_code,
                    int((time.time() - g.t0) * 1000),
                    g.get("llm_ms"),
                    g.get("llm_error"),
                    int(bool(body.get("delete_conversation"))),
                    json.dumps(body.get("agent_state"), ensure_ascii=False),
                ),
            )
    except Exception:
        app.logger.exception("turn log failed (reply unaffected)")
    return response


if __name__ == "__main__":
    leds.start()  # only here: tests and CI import this module without the board's LEDs
    # Same as app.py's __main__ block.
    app.logger.info("Iniciando agente participante | device_id=%s | port=%s | endpoint=%s | db=%s",
                    app.DEVICE_ID, app.LOCAL_PORT, app.PUBLIC_ENDPOINT_URL, DB)
    if app.AUTO_REGISTER_ON_STARTUP:
        try:
            app.register_agent()
        except Exception:
            app.logger.exception("Fallo el auto-registro al arrancar")
    app.app.run(host="0.0.0.0", port=app.LOCAL_PORT, debug=False, use_reloader=False)
