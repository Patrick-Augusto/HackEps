"""Monitoring page for the UNO Q server: activity, conversations, orders, Brain data, silos, logs.

Reads the SQLite written by serve.py (turns) and collector.py (Brain snapshot), and journald.
The only writes are POST /silos/nivel (a manual silo level), POST /silos/verificar ("Verificar ahora": runs the
alert job, which may send one reminder per farm and day) and POST /silos/prueba ("Enviar alerta de prueba": demo,
leaves one farm with ~1 day of feed and re-sends its alert today), docs/SDD_PREVISION.md §9.
Usage: .venv/bin/python tools/unoq/dashboard.py   ->  http://<board-ip>:8080
Auth: one token, $HACKEPS_DASH_TOKEN (EnvironmentFile= in hackeps-dash.service). Without it every page answers with
the login form; type the token there (POST /silos/login sets an HttpOnly, SameSite=Strict cookie) or send
"Authorization: Bearer <T>". The token never travels in a URL: ?token= is ignored (werkzeug and journald log URLs,
and the Logs tab shows journald). Unset = read pages open (warns at startup), writes fail closed (403).
Bind address: HACKEPS_DASH_HOST (default 0.0.0.0). With HACKEPS_DASH_HOST=127.0.0.1 and no token the panel
runs without a password (writes included): reach it with `adb forward tcp:8080 tcp:8080` -> http://localhost:8080.
"""
import hmac
import json
import logging
import math
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from urllib.parse import urlsplit

from flask import Flask, abort, redirect, render_template_string, request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import insights  # noqa: E402
import prevision  # noqa: E402

DB = os.environ.get("HACKEPS_DB", os.path.expanduser("~/hackeps-data/hackeps.db"))
PORT = int(os.environ.get("DASH_PORT", "8080"))
UNITS = ("hackeps-app", "hackeps-cf", "hackeps-ngrok", "hackeps-collector", "hackeps-dash")
AGENT_COLOR = {"PedidoPienso": "#3987e5", "Recordatorios": "#d95926"}  # validated on the dark surface
CONVERSATION_GAP_S = 600
TABS = ("resumen", "conversaciones", "pedidos", "granjas", "silos", "brain", "logs")
LHR_URL_FILE = os.environ.get("LHR_URL_FILE", os.path.expanduser("~/hackeps-data/lhr_url.txt"))

dash = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.WARNING)  # no access log: request lines never reach journald
log = logging.getLogger(__name__)


def token_ok(value):
    """Fail closed: without HACKEPS_DASH_TOKEN in the environment no token is valid."""
    expected = os.environ.get("HACKEPS_DASH_TOKEN", "").strip()
    # Pasted from a terminal it often brings a space or adb's \r: the token is hex, so trimming loses nothing.
    return bool(expected) and hmac.compare_digest(expected.encode(), (value or "").strip().encode())


def solo_local():
    """No token and bound to loopback: only someone on the board itself (or through `adb forward`) reaches the
    panel, so it runs without a password, writes included. On 0.0.0.0 without a token, writes stay closed."""
    if os.environ.get("HACKEPS_DASH_TOKEN") or os.environ.get("HACKEPS_DASH_HOST", "0.0.0.0") not in (
            "127.0.0.1", "localhost", "::1"):
        return False
    # The bind address alone is not proof: the request itself must come from the board, not through a proxy/tunnel.
    proxied = any(request.headers.get(h) for h in ("X-Forwarded-For", "X-Real-IP", "Forwarded"))
    return request.remote_addr in ("127.0.0.1", "::1") and not proxied


def autorizado():
    """Cookie from /silos/login, Bearer header, or the form field. Never the query string."""
    if solo_local():
        return True
    bearer = request.headers.get("Authorization", "")
    return any(token_ok(t) for t in (request.cookies.get("dash_token"), request.form.get("token"),
                                     bearer[7:] if bearer.startswith("Bearer ") else ""))


@dash.before_request
def require_token():
    """Whole panel behind the token. POSTs pass: each one checks Origin + token itself and fails closed (403)."""
    if request.method == "POST" or not os.environ.get("HACKEPS_DASH_TOKEN") or autorizado():
        return None
    tab = request.args.get("tab")
    return render_template_string(PAGE, tab="login", next_tab=tab if tab in TABS else "resumen"), 401


def log_lines():
    try:
        n = int(request.args.get("n", "300"))
    except ValueError:
        return 300
    return min(max(n, 1), 1000)


def rows(sql, args=()):
    if not os.path.exists(DB):
        return []
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args)]
    except sqlite3.OperationalError:  # table not created yet
        return []
    finally:
        con.close()


def hhmm(ts):
    return datetime.fromtimestamp(ts).strftime("%d/%m %H:%M:%S")


def conversations(limit=40):
    """Groups turns: a new conversation starts after delete_conversation, a long gap, or an agent switch."""
    turns = rows("SELECT * FROM turns ORDER BY ts DESC LIMIT 600")[::-1]
    convs, cur = [], None
    for t in turns:
        if cur is None or cur["closed"] or t["agent"] != cur["agent"] or t["ts"] - cur["turns"][-1]["ts"] > CONVERSATION_GAP_S:
            cur = {"agent": t["agent"], "turns": [], "closed": False}
            convs.append(cur)
        cur["turns"].append(t)
        cur["closed"] = bool(t["delete_conversation"])
    for c in convs:
        c["start"], c["end"] = c["turns"][0]["ts"], c["turns"][-1]["ts"]
        c["outcome"] = c["turns"][-1]["estado"] or "-"
    return convs[::-1][:limit]


def orders():
    return insights.pedidos_reloj(db=DB)


def farms_view():
    out = insights.granjas(DB)
    peak = max([r["info"]["kg_animal"] for r in out if r["info"] and "kg_animal" in r["info"]] or [1])
    return out, peak


def mismo_origen():
    """SameSite=Strict already stops cross-site POSTs; an Origin header that is not this host is rejected too."""
    origin = request.headers.get("Origin")
    return origin is None or urlsplit(origin).netloc == request.host


def brain_api():
    """Reminder calls for "Verificar ahora". Lazy: app.py (and its LLM/Brain config) loads only on the click."""
    import app
    return {"create_reminder": app.create_reminder, "list_reminders": app.list_reminders}


now = datetime.now  # tests pin the clock (the job only alerts 08:00-21:00)
ULTIMA = {}  # ponytail: last "Verificar ahora" result in memory, lost on restart; the alerta table keeps the record
PRUEBA = {}  # last "Enviar alerta de prueba" message, same ponytail


def silos_view(ahora=None):
    ahora = ahora or datetime.now()
    out = []
    for f in insights.granjas(DB):
        g = dict(granja=f["granja"], nombre=f["nombre"], motivo=prevision.motivo_no_elegible(f), silos=[])
        g["elegible"] = g["motivo"] is None  # the test-alert button: motivo is overwritten below (sin datos, en camino)
        out.append(g)
        if g["motivo"]:
            g["estado"] = "no elegible"
            continue
        kg_dia = prevision.consumo_diario(f)
        puntos = prevision.ultimos_puntos(f["granja"], DB)
        if not puntos:
            g.update(estado="sin datos", motivo="sin datos: Brain no tiene silos con capacidad para esta granja")
            continue
        entregas = prevision.entregas_reloj(f["granja"], DB, f["pedidos"])
        estoque = prevision.estoque_hoy(puntos, entregas, kg_dia, ahora)
        g.update(kg_dia=kg_dia, plazo=prevision.plazo_entrega(ahora),
                 silos=[dict(p, estimado=estoque[p["silo"]]) for p in puntos])
        if any(v is None for v in estoque.values()):
            g["estado"] = "sin datos"
            continue
        g["dias"] = prevision.dias_hasta_vacio(sum(estoque.values()), kg_dia)
        g["estado"] = "alerta" if prevision.debe_alertar(g["dias"], g["plazo"]) else "ok"
        if g["estado"] == "alerta" and prevision.en_transito(f["granja"], entregas, ahora, DB):  # I9, as verificar
            g.update(estado="en camino", motivo="hay un pedido en camino")
    return out


def activity(hours=24):
    """Turns per hour per agent, last `hours`, as SVG-ready bars."""
    now = time.time()
    start = now - now % 3600 - (hours - 1) * 3600
    counts = {}
    for r in rows("SELECT CAST((ts - ?) / 3600 AS INT) AS h, agent, COUNT(*) AS n FROM turns WHERE ts >= ? GROUP BY h, agent",
                  (start, start)):
        counts.setdefault(r["h"], {})[r["agent"]] = r["n"]
    peak = max([sum(v.values()) for v in counts.values()] or [1])
    bars = []
    for h in range(hours):
        y = 0
        segs = []
        for agent in AGENT_COLOR:
            n = counts.get(h, {}).get(agent, 0)
            if n:
                segs.append({"agent": agent, "n": n, "y": y, "h": n / peak})
                y += n / peak
        label = datetime.fromtimestamp(start + h * 3600).strftime("%H:00")
        bars.append({"label": label, "segs": segs, "total": sum(s["n"] for s in segs)})
    return bars, peak


def journal(lines, query):
    cmd = ["journalctl", "--user", "--no-pager", "-o", "short-iso", "-n", str(lines)]
    for u in UNITS:
        cmd += ["-u", u]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.splitlines()
    except Exception as error:
        log.warning("journalctl failed: %r", error)  # detail in the log, never on the page
        out = ["journalctl falló"]
    secret = os.environ.get("HACKEPS_DASH_TOKEN")
    if secret:  # old journald lines (or a pasted ?token=) may still carry it
        out = [l.replace(secret, "[token]") for l in out]
    if query:
        out = [l for l in out if query.lower() in l.lower()]
    return out[::-1]


@dash.route("/")
def index():
    tab = request.args.get("tab", "resumen")
    ctx = {"tab": tab, "hhmm": hhmm, "colors": AGENT_COLOR, "db": DB}
    day = time.time() - 86400
    kpi = (rows("""SELECT COUNT(*) AS turns, SUM(status >= 500 OR llm_error IS NOT NULL) AS errors,
                   CAST(AVG(latency_ms) AS INT) AS lat, CAST(AVG(llm_ms) AS INT) AS llm,
                   SUM(llm_estado IS NOT NULL AND llm_estado != estado) AS overridden
                   FROM turns WHERE ts >= ?""", (day,)) or [{}])[0]
    last_run = (rows("SELECT * FROM collector_runs ORDER BY ts DESC LIMIT 1") or [None])[0]
    try:
        ctx["lhr_url"] = open(LHR_URL_FILE).read().strip()
    except OSError:
        ctx["lhr_url"] = None
    ctx.update(kpi=kpi, last_run=last_run, orders=orders())
    if tab == "resumen":
        ctx["bars"], ctx["peak"] = activity()
        ctx["recent"] = rows("SELECT * FROM turns ORDER BY ts DESC LIMIT 12")
        ctx["slow"] = rows("SELECT * FROM turns WHERE ts >= ? ORDER BY latency_ms DESC LIMIT 5", (day,))
    elif tab == "conversaciones":
        ctx["convs"] = conversations()
    elif tab == "granjas":
        ctx["farms"], ctx["peak_kg"] = farms_view()
        ctx["fecha_corta"] = insights.fecha_corta
    elif tab == "silos":
        ctx["silos"], ctx["ultima"], ctx["prueba"] = silos_view(), ULTIMA, PRUEBA
        ctx["preordenes"] = rows("""SELECT ts, granja, kilos, json_extract(lineas, '$[0].Pienso') AS pienso, estado,
                                    fecha_entrega FROM preorden ORDER BY ts DESC LIMIT 10""")
        ctx["alertas"] = rows("SELECT dia, granja, reminder_id FROM alerta ORDER BY dia DESC, ts DESC LIMIT 10")
        ctx["autorizado"] = autorizado()  # anyone else on the Wi-Fi sees read-only plus the login form
    elif tab == "brain":
        ctx["program"] = rows("""SELECT p.*, f.nombre, f.tipo, f.vigente FROM program p LEFT JOIN farms f USING (granja)
                                 ORDER BY p.granja, CAST(COALESCE(p.etapa, p.silo) AS INT)""")
        ctx["reminders"] = rows("SELECT * FROM reminders ORDER BY scheduled_at DESC LIMIT 60")
    elif tab == "logs":
        ctx["q"] = request.args.get("q", "")
        ctx["logs"] = journal(log_lines(), ctx["q"])
    return render_template_string(PAGE, **ctx)


@dash.route("/silos/login", methods=["POST"])
def silos_login():
    """The panel login: HACKEPS_DASH_TOKEN once, in a POST body; afterwards the HttpOnly cookie.
    Wrong or unset token: 403, no cookie."""
    tab = request.form.get("tab")  # only a known tab name: never an open redirect
    if not mismo_origen():
        abort(403)
    if not token_ok(request.form.get("token")):
        # The login form again with a plain message (never the typed value): a bare "Forbidden" page left people stuck.
        return render_template_string(PAGE, tab="login", next_tab=tab if tab in TABS else "silos", login_error=True), 403
    resp = redirect("/?tab=" + (tab if tab in TABS else "silos"), 303)
    resp.set_cookie("dash_token", os.environ["HACKEPS_DASH_TOKEN"].strip(), httponly=True, samesite="Strict", path="/")
    return resp


@dash.route("/silos/nivel", methods=["POST"])
def silo_nivel():
    """Stores a manual level point. Never echoes the input back."""
    form = request.form
    if not mismo_origen() or not autorizado():
        abort(403)
    silo = rows("SELECT capacidad FROM silos WHERE granja = ? AND silo = ?", (form.get("granja", ""), form.get("silo", "")))
    try:
        kg = float(form.get("kg", ""))
    except ValueError:
        kg = math.nan
    if not silo or not 0 <= kg <= float(silo[0]["capacidad"] or 0):  # nan/inf fail the comparison
        return "Nivel no guardado: el silo no existe o los kg no están entre 0 y su capacidad.", 400
    con = sqlite3.connect(DB, timeout=5)
    with con:
        con.execute("INSERT INTO silo_nivel (ts, granja, silo, kg, origen) VALUES (?,?,?,?, 'manual')",
                    (time.time(), form["granja"], form["silo"], kg))
    con.close()
    return redirect("/?tab=silos", 303)


@dash.route("/silos/verificar", methods=["POST"])
def silos_verificar():
    """Runs the alert job now, without the collector's quiet window (§7: manual demo action). I7 still holds:
    at most one reminder per farm and day. The result is shown on the Silos tab; nothing from the form is echoed."""
    if not mismo_origen() or not autorizado():
        abort(403)
    ahora = now()
    ULTIMA.update(ts=ahora.timestamp(), res=prevision.verificar(ahora, brain_api(), DB))
    return redirect("/?tab=silos", 303)


@dash.route("/silos/prueba", methods=["POST"])
def silos_prueba():
    """Demo button: prevision.disparar_prueba for one eligible farm (overrides I7 and the 08-21 window, never I9).
    The message is built from the DB (farm name, pre-order lines, verificar's motivo), never from the form."""
    if not mismo_origen() or not autorizado():
        abort(403)
    ahora = now()
    r = prevision.disparar_prueba(request.form.get("granja", ""), ahora, brain_api(), DB)
    if r is None:
        return "Alerta no enviada: la granja no existe o no entra en la previsión.", 400
    ok = r["motivo"] == "recordatorio enviado"
    if ok:
        pre = rows("SELECT lineas FROM preorden WHERE id = ?", (r["preorden_id"],))
        texto = "Alerta enviada a %s: %s. Mira el reloj." % (
            r["nombre"], prevision.resumen(json.loads(pre[0]["lineas"])) if pre else "pre-orden")
    else:
        texto = "Alerta no enviada a %s: %s." % (r["nombre"], r["motivo"] or r["estado"])
    PRUEBA.update(ts=ahora.timestamp(), ok=ok, texto=texto)
    return redirect("/?tab=silos", 303)


PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="same-origin">{# no-referrer makes browsers POST with Origin: null (403) #}
<title>raton4 monitor</title>
{% if tab in ('resumen', 'logs') %}<meta http-equiv="refresh" content="15">{% endif %}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root { color-scheme: dark;
  --ink:#14120f; --soil:#2a2620; --line:#3a352d; --dust:#9c9483; --chalk:#ededE6;
  --field:#8cc63f; --straw:#f2b544; --oxide:#e2553b; }
* { box-sizing: border-box; }
body { margin:0; background:var(--ink); color:var(--chalk); font:16px/1.45 "Barlow Semi Condensed", sans-serif; }
header { display:flex; align-items:baseline; gap:24px; flex-wrap:wrap; padding:20px 24px 0; }
h1 { font-size:26px; font-weight:700; margin:0; letter-spacing:.01em; }
nav a { color:var(--dust); text-decoration:none; margin-right:18px; font-weight:600; padding-bottom:6px; }
nav a[aria-current] { color:var(--chalk); border-bottom:2px solid var(--field); }
nav a:focus-visible, button:focus-visible, input:focus-visible { outline:2px solid var(--straw); outline-offset:2px; }
main { padding:16px 24px 48px; max-width:1280px; }
.health { color:var(--dust); font-size:14px; margin-left:auto; }
.ok { color:var(--field); } .bad { color:var(--oxide); }
.tiles { display:flex; flex-wrap:wrap; gap:0; border-top:1px solid var(--line); border-bottom:1px solid var(--line); margin:8px 0 28px; }
.tile { padding:14px 28px 14px 0; margin-right:28px; border-right:1px solid var(--line); }
.tile:last-child { border-right:0; }
.tile b { display:block; font-size:34px; font-weight:700; line-height:1.1; font-variant-numeric:tabular-nums; }
.tile span { color:var(--dust); font-size:14px; }
h2 { font-size:19px; font-weight:600; margin:28px 0 10px; }
table { border-collapse:collapse; width:100%; font-size:15px; }
th { text-align:left; color:var(--dust); font-weight:500; border-bottom:1px solid var(--line); padding:6px 10px 6px 0; }
td { border-bottom:1px solid var(--soil); padding:7px 10px 7px 0; vertical-align:top; }
td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; }
.muted { color:var(--dust); }
.tag { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:baseline; }
.legend { color:var(--dust); font-size:14px; margin:0 0 8px; } .legend span { margin-right:16px; }
svg text { fill:var(--dust); font:12px "Barlow Semi Condensed", sans-serif; }
.conv { border-left:2px solid var(--line); padding:4px 0 4px 16px; margin:0 0 22px; }
.conv h3 { margin:0 0 6px; font-size:16px; font-weight:600; }
.msg { margin:4px 0; max-width:820px; white-space:pre-line; }
.msg .who { color:var(--dust); font-size:13px; display:block; }
.user { color:var(--chalk); } .bot { color:#cfcbbf; }
pre { font:13px/1.5 ui-monospace, Menlo, monospace; white-space:pre-wrap; word-break:break-word; margin:0; }
form { margin:0 0 12px; } input, button { background:var(--soil); color:var(--chalk); border:1px solid var(--line); padding:6px 10px; font:inherit; }
.scroll { overflow-x:auto; }
td form { display:flex; gap:6px; margin:0; } td form input { width:7.5em; padding:3px 8px; }
button { cursor:pointer; padding:3px 12px; font-weight:600; } button:hover { border-color:var(--field); }
form.verificar { display:flex; gap:12px; align-items:baseline; flex-wrap:wrap; margin:4px 0 8px; }
form.verificar button { padding:6px 16px; border-color:var(--field); }
.farm h2 { margin-bottom:2px; } .estado { font-size:15px; font-weight:600; margin-left:10px; }
.estado.alerta { color:var(--oxide); } .estado.ok { color:var(--field); } .estado.sin { color:var(--straw); }
.estado.en { color:var(--dust); }
form.prueba { display:flex; gap:10px; align-items:baseline; flex-wrap:wrap; margin:6px 0 10px; }
form.prueba button { padding:5px 14px; border:1px dashed var(--straw); color:var(--straw); }
form.prueba button:hover { background:#3a2f17; }
.aviso { border-left:3px solid var(--oxide); padding:6px 0 6px 12px; margin:10px 0 4px; max-width:820px; }
.aviso.ok { border-left-color:var(--field); }
@media (max-width:640px) { header, main { padding-left:16px; padding-right:16px; } .tile { padding-right:16px; margin-right:16px; } }
</style></head><body>
<header>
  <h1>raton4</h1>
  {% if tab != 'login' %}<nav>{% for t, label in [('resumen','Resumen'),('conversaciones','Conversaciones'),('pedidos','Pedidos'),('granjas','Granjas'),('silos','Silos'),('brain','Datos Brain'),('logs','Logs')] %}
    <a href="?tab={{t}}" {% if tab == t %}aria-current="page"{% endif %}>{{label}}</a>{% endfor %}</nav>
  <div class="health">Brain snapshot:
    {% if last_run %}<span class="{{ 'ok' if last_run.ok else 'bad' }}">{{ 'ok' if last_run.ok else 'falló' }}</span> {{ hhmm(last_run.ts) }}
    {% else %}<span class="muted">todavía no</span>{% endif %}
    {% if lhr_url %} · Granjero: <a href="{{ lhr_url }}" style="color:inherit">{{ lhr_url }}</a>{% endif %}</div>{% endif %}
</header>
<main>
{% if tab == 'login' %}
  <form method="post" action="/silos/login" class="verificar">
    <input type="hidden" name="tab" value="{{ next_tab }}">
    <input type="password" name="token" required autocomplete="current-password" aria-label="Token del panel"><button>Entrar</button>
    <span class="muted">Panel protegido: entra con el token del panel (HACKEPS_DASH_TOKEN).</span>
    {% if login_error %}<p class="bad" role="alert">Token incorrecto. Cópialo de nuevo y vuelve a intentarlo.</p>{% endif %}</form>
{% else %}
<div class="tiles" aria-label="Últimas 24 horas">
  <div class="tile"><b>{{ kpi.turns or 0 }}</b><span>turnos en 24 h</span></div>
  <div class="tile"><b class="{{ 'bad' if kpi.errors else '' }}">{{ kpi.errors or 0 }}</b><span>errores</span></div>
  <div class="tile"><b>{{ '%.1f'|format((kpi.lat or 0) / 1000) }} s</b><span>respuesta media</span></div>
  <div class="tile"><b>{{ '%.1f'|format((kpi.llm or 0) / 1000) }} s</b><span>de eso, LLM</span></div>
  <div class="tile"><b>{{ kpi.overridden or 0 }}</b><span>estados corregidos por Python</span></div>
  <div class="tile"><b>{{ orders|length }}</b><span>pedidos creados</span></div>
</div>

{% if tab == 'resumen' %}
  <h2>Turnos por hora</h2>
  <p class="legend">{% for a, c in colors.items() %}<span><i class="tag" style="background:{{c}}"></i>{{a}}</span>{% endfor %}</p>
  <div class="scroll"><svg viewBox="0 0 960 180" width="100%" role="img" aria-label="Turnos por hora, últimas 24 horas">
    <line x1="0" y1="150" x2="960" y2="150" stroke="#3a352d"/>
    {% for b in bars %}{% set x = loop.index0 * 40 + 6 %}
      {% for s in b.segs %}
        <rect x="{{x}}" y="{{ 150 - (s.y + s.h) * 130 + 1 }}" width="28" height="{{ [s.h * 130 - 2, 2]|max }}" rx="3" fill="{{ colors[s.agent] }}">
          <title>{{ b.label }} · {{ s.agent }}: {{ s.n }} turnos</title></rect>
      {% endfor %}
      {% if b.total %}<text x="{{ x + 14 }}" y="{{ 150 - (b.segs|sum(attribute='h')) * 130 - 6 }}" text-anchor="middle">{{ b.total }}</text>{% endif %}
      {% if loop.index0 % 3 == 0 %}<text x="{{ x + 14 }}" y="170" text-anchor="middle">{{ b.label }}</text>{% endif %}
    {% endfor %}
  </svg></div>

  <h2>Últimos turnos</h2>
  <div class="scroll"><table>
    <tr><th>Hora</th><th>Agente</th><th>Usuario</th><th>Estado</th><th class="num">Total</th><th class="num">LLM</th><th>HTTP</th></tr>
    {% for t in recent %}<tr>
      <td class="muted">{{ hhmm(t.ts) }}</td>
      <td><i class="tag" style="background:{{ colors.get(t.agent, '#9c9483') }}"></i>{{ t.agent }}</td>
      <td>{{ t.user_text }}</td>
      <td>{{ t.estado }}{% if t.llm_estado and t.llm_estado != t.estado %} <span class="muted">(LLM: {{ t.llm_estado }})</span>{% endif %}</td>
      <td class="num">{{ '%.1f'|format(t.latency_ms / 1000) }} s</td>
      <td class="num">{{ '%.1f'|format((t.llm_ms or 0) / 1000) }} s</td>
      <td class="{{ 'bad' if t.status >= 500 else 'muted' }}">{{ t.status }}</td></tr>
    {% else %}<tr><td colspan="7" class="muted">Sin turnos todavía. Habla con el reloj y aparecerán aquí.</td></tr>{% endfor %}
  </table></div>

  {% if slow %}<h2>Más lentos (24 h)</h2>
  <table><tr><th>Hora</th><th>Usuario</th><th class="num">Total</th><th class="num">LLM</th><th>Error</th></tr>
    {% for t in slow %}<tr><td class="muted">{{ hhmm(t.ts) }}</td><td>{{ t.user_text }}</td>
      <td class="num">{{ '%.1f'|format(t.latency_ms / 1000) }} s</td><td class="num">{{ '%.1f'|format((t.llm_ms or 0) / 1000) }} s</td>
      <td class="bad">{{ t.llm_error or '' }}</td></tr>{% endfor %}</table>{% endif %}

{% elif tab == 'conversaciones' %}
  {% for c in convs %}<section class="conv" style="border-color:{{ colors.get(c.agent, '#3a352d') }}">
    <h3>{{ c.agent }} <span class="muted">· {{ hhmm(c.start) }} – {{ hhmm(c.end)[6:] }} · {{ c.turns|length }} turnos · {{ c.outcome }}</span></h3>
    {% for t in c.turns %}
      <p class="msg user"><span class="who">Tú</span>{{ t.user_text }}</p>
      <p class="msg bot"><span class="who">Asistente · {{ t.estado }}</span>{{ t.reply }}</p>
    {% endfor %}</section>
  {% else %}<p class="muted">Sin conversaciones todavía.</p>{% endfor %}

{% elif tab == 'pedidos' %}
  <table><tr><th>Hora</th><th>Pedido</th><th>Granja</th><th class="num">Kilos</th><th>Respuesta</th></tr>
    {% for o in orders %}<tr><td class="muted">{{ hhmm(o.ts) }}</td><td>{{ o.ids }}</td><td>{{ o.granja }}</td>
      <td class="num">{{ '{:,.0f}'.format(o.kilos).replace(',', '.') }}</td><td>{{ o.reply }}</td></tr>
    {% else %}<tr><td colspan="5" class="muted">Ningún pedido creado desde que el registro está activo.</td></tr>{% endfor %}</table>

{% elif tab == 'granjas' %}
  <h2>Granjas: Brain cruzado con clima y pedidos del reloj</h2>
  <p class="legend">Días de etapa estimados con la media de consumo desde la entrada del lote (Brain no da histórico). Clima: Open-Meteo, próximos 3 días.</p>
  <div class="scroll"><table>
    <tr><th>Granja</th><th>Lote</th><th class="num">Animales</th><th class="num">Días</th><th>kg por animal</th>
      <th>Etapa actual</th><th>Máx. °C</th><th>Último pedido del reloj</th><th>Avisos</th></tr>
    {% for f in farms %}{% set i = f.info %}<tr>
      <td>{{ f.granja }} {{ f.nombre }}<br><span class="muted">{{ f.tipo|lower }} · {{ f.localidad|capitalize }}{% if not f.vigente %} · no vigente{% endif %}</span></td>
      {% if i %}<td>{{ i.lotes|join(', ') }}</td><td class="num">{{ i.animales }}</td><td class="num">{{ i.dias }}</td>
      {% else %}<td class="muted" colspan="3">Sin lote activo</td>{% endif %}
      <td>{% if i and i.kg_animal %}<svg width="90" height="10" role="img" aria-label="{{ '%.1f'|format(i.kg_animal) }} kg por animal">
          <rect width="90" height="10" rx="3" fill="#2a2620"/><rect width="{{ 90 * i.kg_animal / peak_kg }}" height="10" rx="3" fill="#8cc63f"/></svg>
          {{ '%.1f'|format(i.kg_animal)|replace('.', ',') }}{% elif f.tipo == 'MADRES' %}<span class="muted">sin consumo en Brain</span>{% else %}<span class="muted">-</span>{% endif %}</td>
      <td>{% if i and i.pienso %}{{ i.etapa }} {{ i.pienso }}: {% if not i.pendiente %}completa{% if i.siguiente %}, sigue {{ i.siguiente }}{% endif %}{% else %}faltan {{ '%.0f'|format(i.pendiente) }} kg{% if i.dias_etapa %}, ~{{ i.dias_etapa }} días{% else %} <span class="muted">(varios lotes)</span>{% endif %}{% endif %}{% else %}<span class="muted">-</span>{% endif %}</td>
      <td class="num">{% for d in f.clima if d.tmax is not none %}<span class="{{ 'bad' if d.tmax >= 30 else '' }}">{{ '%.0f'|format(d.tmax) }}</span>{% if not loop.last %} / {% endif %}{% else %}<span class="muted">-</span>{% endfor %}</td>
      <td>{% if f.pedido %}{{ f.pedido.ids }}: {{ '%.0f'|format(f.pedido.kilos) }} kg {{ f.pedido.piensos|join('+') }}<br><span class="muted">{{ fecha_corta(f.pedido.ts) }}</span>{% else %}<span class="muted">ninguno</span>{% endif %}</td>
      <td>{% for a in f.avisos %}<span class="{{ 'bad' if 'Calor' in a or 'vigente' in a else '' }}" style="{{ '' if 'Calor' in a or 'vigente' in a else 'color:var(--straw)' }}">{{ a }}</span><br>{% else %}<span class="muted">-</span>{% endfor %}</td>
    </tr>{% else %}<tr><td colspan="9" class="muted">Sin snapshot de Brain todavía.</td></tr>{% endfor %}
  </table></div>

{% elif tab == 'silos' %}
  {% macro kg(x) %}{{ '{:,.0f}'.format(x).replace(',', '.') }}{% endmacro %}
  <p class="legend">Nivel estimado = último nivel guardado + entregas de pedidos del reloj − consumo medio del lote, repartido por capacidad.
  </p>
  {% if not autorizado %}<form method="post" action="/silos/login" class="verificar">
    <input type="password" name="token" required autocomplete="current-password" aria-label="Token del panel"><button>Entrar</button>
    <span class="muted">Solo lectura: entra con el token del panel para guardar niveles y verificar.</span></form>{% endif %}
  {% if autorizado %}<form method="post" action="/silos/verificar" class="verificar">
    <button>Verificar ahora</button>
    <span class="muted">Avisa al reloj de las granjas en alerta, como mucho una vez al día por granja.</span></form>{% endif %}
  {% if prueba %}<p class="aviso {{ 'ok' if prueba.ok else '' }}" role="status">{{ prueba.texto }}
    <span class="muted">(prueba, {{ hhmm(prueba.ts) }})</span></p>{% endif %}
  {% if ultima %}<h2>Última verificación, {{ hhmm(ultima.ts) }}</h2>
  <div class="scroll"><table>
    <tr><th>Granja</th><th>Estado</th><th class="num">Días hasta vacío</th><th class="num">Entrega en</th><th>Detalle</th><th>Recordatorio</th></tr>
    {% for r in ultima.res %}<tr><td>{{ r.granja }} {{ r.nombre }}</td>
      <td class="{{ 'bad' if r.estado in ('alerta', 'error') else 'ok' if r.estado == 'ok' else 'muted' }}">{{ r.estado }}</td>
      <td class="num">{{ '%.1f'|format(r.dias_hasta_vacio)|replace('.', ',') if r.dias_hasta_vacio is not none else '-' }}</td>
      <td class="num">{{ r.plazo if r.plazo is not none else '-' }}</td>
      <td class="muted">{{ r.motivo or '' }}</td><td>{{ r.reminder_id or '-' }}</td></tr>
    {% else %}<tr><td colspan="6" class="muted">Ninguna granja que verificar (o PREVISION_OFF=1).</td></tr>{% endfor %}
  </table></div>{% endif %}
  {% for g in silos if not g.motivo or g.silos %}<section class="farm">
    <h2>{{ g.granja }} {{ g.nombre }}<span class="estado {{ g.estado.split()[0] }}">{{ g.estado }}</span>{% if g.motivo %} <span class="muted">· {{ g.motivo }}</span>{% endif %}</h2>
    <p class="legend"><span>{{ '%.1f'|format(g.kg_dia)|replace('.', ',') }} kg/día</span>
      <span>{% if g.dias is defined %}vacío en {{ '%.1f'|format(g.dias)|replace('.', ',') }} días{% else %}falta el nivel de algún silo{% endif %}</span>
      <span>entrega en {{ g.plazo }} {{ 'día' if g.plazo == 1 else 'días' }}</span></p>
    {% if autorizado and g.elegible %}<form method="post" action="/silos/prueba" class="prueba">
      <input type="hidden" name="granja" value="{{ g.granja }}"><button>Enviar alerta de prueba</button>
      <span class="muted">Prueba para la demo: deja la granja con 1 día de pienso y avisa al reloj, aunque ya se avisara hoy.</span></form>{% endif %}
    <div class="scroll"><table>
      <tr><th>Silo</th><th class="num">Capacidad</th><th>Estimado hoy</th><th>Último nivel guardado</th><th>Nuevo nivel (kg)</th></tr>
      {% for s in g.silos %}<tr>
        <td>{{ s.silo }}</td><td class="num">{{ kg(s.capacidad or 0) }}</td>
        <td>{% if s.estimado is not none %}<svg width="90" height="10" role="img" aria-label="{{ '%.0f'|format(100 * s.estimado / (s.capacidad or 1)) }}% lleno">
            <rect width="90" height="10" rx="3" fill="#2a2620"/><rect width="{{ [90 * s.estimado / (s.capacidad or 1), 90]|min }}" height="10" rx="3" fill="{{ '#e2553b' if g.estado == 'alerta' else '#8cc63f' }}"/></svg>
            {{ kg(s.estimado) }} kg{% else %}<span class="muted">sin datos</span>{% endif %}</td>
        <td>{% if s.ts %}{{ kg(s.kg) }} kg <span class="muted">{{ hhmm(s.ts)[:11] }}</span>{% else %}<span class="muted">nunca</span>{% endif %}</td>
        <td>{% if autorizado %}<form method="post" action="/silos/nivel">
            <input type="hidden" name="granja" value="{{ g.granja }}"><input type="hidden" name="silo" value="{{ s.silo }}">
            <input type="number" name="kg" min="0" max="{{ s.capacidad or 0 }}" step="any" required aria-label="Nuevo nivel del silo {{ s.silo }} de {{ g.nombre }}, en kg">
            <button>Guardar</button></form>{% else %}<span class="muted">-</span>{% endif %}</td>
      </tr>{% endfor %}
    </table></div></section>
  {% endfor %}
  {% set fuera = silos|selectattr('motivo')|rejectattr('silos')|list %}
  {% if fuera %}<h2>Fuera de la previsión</h2>
  <table><tr><th>Granja</th><th>Motivo</th></tr>
    {% for g in fuera %}<tr><td>{{ g.granja }} {{ g.nombre }}</td><td class="muted">{{ g.motivo }}</td></tr>{% endfor %}</table>{% endif %}
  {% if not silos %}<p class="muted">Sin snapshot de Brain todavía.</p>{% endif %}
  <h2>Pre-órdenes</h2>
  <div class="scroll"><table>
    <tr><th>Preparada</th><th>Granja</th><th class="num">Kilos</th><th>Pienso</th><th>Estado</th><th>Entrega</th></tr>
    {% for p in preordenes %}<tr><td class="muted">{{ hhmm(p.ts)[:11] }}</td><td>{{ p.granja }}</td>
      <td class="num">{{ kg(p.kilos) }}</td><td>{{ p.pienso or '-' }}</td>
      <td class="{{ 'ok' if p.estado == 'aceptada' else '' if p.estado == 'pendiente' else 'muted' }}">{{ p.estado }}</td>
      <td>{% if p.fecha_entrega %}{{ p.fecha_entrega[6:8] }}/{{ p.fecha_entrega[4:6] }}{% else %}-{% endif %}</td></tr>
    {% else %}<tr><td colspan="6" class="muted">Ninguna todavía: se preparan cuando una granja entra en alerta.</td></tr>{% endfor %}
  </table></div>
  <h2>Avisos al reloj</h2>
  <table><tr><th>Día</th><th>Granja</th><th>Recordatorio</th></tr>
    {% for a in alertas %}<tr><td>{{ a.dia }}</td><td>{{ a.granja }}</td>
      <td>{% if a.reminder_id %}{{ a.reminder_id }}{% else %}<span style="color:var(--straw)">pendiente</span>{% endif %}</td></tr>
    {% else %}<tr><td colspan="3" class="muted">Ningún aviso enviado todavía.</td></tr>{% endfor %}</table>

{% elif tab == 'brain' %}
  <h2>Programa de pienso: prevista frente a real</h2>
  <div class="scroll"><table>
    <tr><th>Granja</th><th>Etapa / silo</th><th>Pienso</th><th class="num">Prevista</th><th class="num">Real</th><th class="num">Restante máx.</th><th>Avance</th></tr>
    {% for p in program %}{% set maxk = (p.prevista or 0) * (1 + (p.desvio or 0) / 100) %}<tr>
      <td>{{ p.granja }} {{ p.nombre }}{% if not p.vigente %} <span class="muted">(no vigente)</span>{% endif %}</td>
      <td>{{ p.etapa or ('silo ' ~ p.silo) }}</td><td>{{ p.pienso }}</td>
      <td class="num">{{ '%.0f'|format(p.prevista or 0) }}</td><td class="num">{{ '%.0f'|format(p.real or 0) }}</td>
      <td class="num">{{ '%.0f'|format([maxk - (p.real or 0), 0]|max) }}</td>
      <td><svg width="120" height="10" role="img" aria-label="{{ '%.0f'|format(100 * (p.real or 0) / (p.prevista or 1)) }}% de lo previsto">
        <rect width="120" height="10" rx="3" fill="#2a2620"/>
        <rect width="{{ [120 * (p.real or 0) / (p.prevista or 1), 120]|min }}" height="10" rx="3" fill="#3987e5"/></svg></td></tr>
    {% else %}<tr><td colspan="7" class="muted">Sin snapshot de Brain todavía.</td></tr>{% endfor %}
  </table></div>
  <h2>Recordatorios</h2>
  <table><tr><th>Id</th><th>Programado</th><th>Texto</th><th>Tono</th><th>Estado</th></tr>
    {% for r in reminders %}<tr><td class="muted">{{ r.reminder_id }}</td><td>{{ (r.scheduled_at or '').replace('T', ' ')[:16] }}</td>
      <td>{{ r.text or 'Alarma sin texto' }}</td><td>{{ r.tone }}</td><td>{{ r.status }}</td></tr>{% endfor %}</table>

{% elif tab == 'logs' %}
  <form><input type="hidden" name="tab" value="logs"><input name="q" value="{{ q }}" placeholder="Filtrar (ej. ERROR, Peticion)" aria-label="Filtrar logs">
    <span class="muted">Más recientes primero · se actualiza cada 15 s</span></form>
  <pre>{% for l in logs %}<span class="{{ 'bad' if 'ERROR' in l or 'Traceback' in l else '' }}">{{ l }}</span>
{% endfor %}</pre>
{% endif %}
{% endif %}
</main></body></html>"""


if __name__ == "__main__":
    if not os.environ.get("HACKEPS_DASH_TOKEN"):
        logging.basicConfig()
        logging.getLogger("dashboard").warning(
            "HACKEPS_DASH_TOKEN not set: dashboard is OPEN (transcripts, reminders, logs) to the whole LAN")
    dash.run(host=os.environ.get("HACKEPS_DASH_HOST", "0.0.0.0"), port=PORT, debug=False, use_reloader=False)
