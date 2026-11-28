"""Panel del granjero: la granja de un vistazo, en el móvil y por la URL pública de ngrok.

serve.py lo monta en la misma app Flask que /agent (el plan gratis de ngrok da un solo túnel).
Solo datos de granja, solo lectura, desde el SQLite del colector: no llama a Brain en cada visita.
Conversaciones y logs siguen en el panel interno (dashboard.py, solo red local).
"""
import os
import sys
from datetime import date, datetime

from flask import Blueprint, abort, redirect, render_template_string

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import insights  # noqa: E402
from PedidoPienso.pp_rules import KILOS_MIN_PEDIDO  # noqa: E402

DB = os.environ.get("HACKEPS_DB", os.path.expanduser("~/hackeps-data/hackeps.db"))
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]

granjero = Blueprint("granjero", __name__)


def _kg(v):
    return "{:,.0f}".format(v or 0).replace(",", ".")


def etapas(g):
    """Filas del programa de engorde listas para la barra: real frente a prevista, con la franja mín-máx."""
    filas = sorted((p for p in g["programa"] if p["etapa"] is not None), key=lambda p: float(p["etapa"]))
    actual = g["info"]["etapa"] if g["info"] and "etapa" in g["info"] else None
    out = []
    for p in filas:
        prevista, real = p["prevista"] or 0, p["real"] or 0
        lo, hi = prevista * (1 - (p["desvio_inf"] or 0) / 100), prevista * (1 + (p["desvio"] or 0) / 100)
        escala = max(hi, real) * 1.08 or 1  # aire a la derecha: se ve dónde acaba la franja
        e = int(float(p["etapa"]))
        out.append({"etapa": e, "pienso": p["pienso"], "descripcion": p["descripcion"], "real": real,
                    "prevista": prevista, "lo": lo, "hi": hi, "x": lambda v, s=escala: round(300 * v / s, 1),
                    "ahora": e == actual, "pasa": real > hi, "pct": round(100 * real / prevista) if prevista else 0})
    return out


def proximo(g):
    """La frase que importa: qué toca pedir y cuánto cabe. Misma regla que el agente (cabe = máx - real, tope silos)."""
    info = g["info"]
    if not info:
        return {"titulo": "Sin lote activo", "detalle": "Brain no tiene ningún lote activo en esta granja."}
    if "etapa" not in info:
        return {"titulo": "{} madres en el lote {}".format(_kg(info["animales"]), ", ".join(info["lotes"])),
                "detalle": "Cada silo lleva su pienso. Brain no da consumo de madres."}
    fila = next(e for e in etapas(g) if e["etapa"] == info["etapa"])
    cabe = min(fila["hi"] - fila["real"], sum(s["capacidad"] or 0 for s in g["silos"]))
    if not info["pendiente"]:
        return {"titulo": "Etapa {} completa".format(info["etapa"]),
                "detalle": "Siguiente pienso: {}.".format(info["siguiente"]) if info["siguiente"] else "Última etapa del programa."}
    detalle = ("Unos {} días al ritmo medio del lote (estimado).".format(info["dias_etapa"]) if info["dias_etapa"]
               else "Hay varios lotes activos: sin estimación de días.")
    pedir = ("Puedes pedir de {} a {} kg de {}.".format(_kg(KILOS_MIN_PEDIDO), _kg(cabe), info["pienso"]) if cabe >= KILOS_MIN_PEDIDO
             else "Esta etapa ya no admite un pedido de {} kg.".format(_kg(KILOS_MIN_PEDIDO)))
    return {"titulo": "Faltan {} kg de {}".format(_kg(info["pendiente"]), info["pienso"]),
            "subtitulo": "Etapa {}".format(info["etapa"]), "detalle": detalle, "pedir": pedir}


def _dia(fecha):
    d = date.fromisoformat(fecha)
    return "Hoy" if d == date.today() else "{} {}".format(DIAS[d.weekday()], d.day)


def _ctx():
    ts = insights.snapshot_ts(DB)
    return {"actualizado": datetime.fromtimestamp(ts).strftime("%d/%m %H:%M") if ts else None, "kg": _kg,
            "dia": _dia, "fecha_corta": insights.fecha_corta, "calor_c": insights.CALOR_C}


@granjero.route("/")
def inicio():
    return redirect("granja")


@granjero.route("/granja")
def lista():
    granjas = [dict(g, proximo=proximo(g)) for g in insights.granjas(DB) if g["vigente"]]
    return render_template_string(PAGE, vista="lista", granjas=granjas, **_ctx())


@granjero.route("/granja/<codigo>")
def granja(codigo):
    found = insights.granjas(DB, codigo)
    if not found:
        abort(404)
    g = found[0]
    return render_template_string(PAGE, vista="granja", g=g, proximo=proximo(g), etapas=etapas(g), **_ctx())


PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ g.nombre if vista == 'granja' else 'Mis granjas' }}</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
/* Claro por defecto: se mira en la granja, a pleno sol. Oscuro si el móvil lo pide. */
:root { --bg:#f2f3f1; --card:#ffffff; --ink:#1c1e19; --soft:#5d6157; --line:#d9dbd5; --track:#e4e6e1; --band:#c9ccc3;
  --field:#4d7a1a; --straw:#a86f00; --oxide:#b33b1e; color-scheme: light; }
@media (prefers-color-scheme: dark) { :root { --bg:#14120f; --card:#1e1b17; --ink:#ededE6; --soft:#a59d8c; --line:#3a352d;
  --track:#2a2620; --band:#4a443a; --field:#8cc63f; --straw:#f2b544; --oxide:#e2553b; color-scheme: dark; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:17px/1.45 "Barlow Semi Condensed", sans-serif; }
main { max-width:640px; padding:20px 16px 56px; }
a { color:inherit; }
a:focus-visible { outline:3px solid var(--straw); outline-offset:2px; }
.back { display:inline-block; color:var(--soft); text-decoration:none; font-weight:600; padding:6px 0; margin-bottom:6px; }
h1 { font-size:34px; line-height:1.05; font-weight:700; margin:0; }
.meta { color:var(--soft); margin:6px 0 0; }
.next { background:var(--card); border-left:6px solid var(--field); padding:16px 18px; margin:22px 0 30px; }
.next .sub { color:var(--soft); font-weight:600; }
.next .big { font-size:30px; font-weight:700; line-height:1.1; margin:2px 0 8px; font-variant-numeric:tabular-nums; }
.next p { margin:4px 0; }
.next .pedir { font-weight:600; }
h2 { font-size:21px; font-weight:700; margin:34px 0 4px; }
h2 + .hint { color:var(--soft); font-size:15px; margin:0 0 14px; }
.stage { margin:0 0 18px; }
.stage .row { display:flex; justify-content:space-between; gap:12px; align-items:baseline; }
.stage b { font-weight:600; }
.stage .num { font-variant-numeric:tabular-nums; color:var(--soft); white-space:nowrap; }
.stage svg { display:block; width:100%; height:22px; margin-top:4px; }
.now { color:var(--field); font-weight:700; }
.warn { color:var(--oxide); font-weight:600; }
.heat { color:var(--straw); font-weight:600; }
.days { display:grid; grid-template-columns:repeat(3,1fr); border-top:1px solid var(--line); border-bottom:1px solid var(--line); }
.days div { padding:12px 0; }
.days div + div { padding-left:14px; border-left:1px solid var(--line); }
.days b { display:block; font-size:28px; line-height:1.1; font-variant-numeric:tabular-nums; }
.days span { color:var(--soft); }
ul.plain { list-style:none; padding:0; margin:0; }
ul.plain li { display:flex; justify-content:space-between; gap:12px; padding:11px 0; border-bottom:1px solid var(--line); }
ul.plain li span:last-child { color:var(--soft); text-align:right; font-variant-numeric:tabular-nums; }
.farm { display:block; text-decoration:none; padding:16px 0; border-bottom:1px solid var(--line); }
.farm:first-of-type { border-top:1px solid var(--line); }
.farm .name { font-size:22px; font-weight:700; }
.farm .line { display:block; margin-top:2px; }
.farm .soft { color:var(--soft); }
footer { color:var(--soft); font-size:14px; margin-top:40px; }
</style></head><body><main>
{% if vista == 'lista' %}
  <h1>Mis granjas</h1>
  <p class="meta">Qué toca pedir en cada una.</p>
  <div style="margin-top:22px">
  {% for f in granjas %}
    <a class="farm" href="granja/{{ f.granja }}">
      <span class="name">{{ f.nombre }}</span> <span class="soft">{{ f.granja }} · {{ f.localidad|capitalize }}</span>
      <span class="line">{% if f.proximo.subtitulo %}{{ f.proximo.subtitulo }}: {% endif %}{{ f.proximo.titulo }}</span>
      {% for a in f.avisos %}<span class="line {{ 'heat' if 'Calor' in a else 'warn' }}">⚠ {{ a }}</span>{% endfor %}
    </a>
  {% endfor %}
  </div>
{% else %}
  <a class="back" href="../granja">‹ Mis granjas</a>
  <h1>{{ g.nombre }}</h1>
  <p class="meta">{{ g.tipo|capitalize }} · {{ g.localidad|capitalize }}{% if g.info %} · lote {{ g.info.lotes|join(', ') }}, {{ kg(g.info.animales) }} {{ 'madres' if g.tipo == 'MADRES' else 'animales' }}, {{ g.info.dias }} días{% endif %}{% if not g.vigente %} · <span class="warn">no vigente</span>{% endif %}</p>

  <section class="next" aria-label="Próximo pedido">
    {% if proximo.subtitulo %}<div class="sub">{{ proximo.subtitulo }}</div>{% endif %}
    <div class="big">{{ proximo.titulo }}</div>
    <p>{{ proximo.detalle }}</p>
    {% if proximo.pedir %}<p class="pedir">{{ proximo.pedir }}</p>{% endif %}
    {% for a in g.avisos %}<p class="{{ 'heat' if 'Calor' in a else 'warn' }}">⚠ {{ a }}</p>{% endfor %}
  </section>

  {% if etapas %}
  <h2>Programa de pienso</h2>
  <p class="hint">Consumido frente a lo previsto. La franja gris es lo permitido (mínimo a máximo).</p>
  {% for e in etapas %}
    <div class="stage">
      <div class="row"><span><b>Etapa {{ e.etapa }} · {{ e.pienso }}</b>{% if e.ahora %} <span class="now">● ahora</span>{% endif %}</span>
        <span class="num">{{ kg(e.real) }} / {{ kg(e.prevista) }} kg</span></div>
      <svg viewBox="0 0 300 22" preserveAspectRatio="none" role="img"
           aria-label="Etapa {{ e.etapa }}: {{ kg(e.real) }} de {{ kg(e.prevista) }} kilos, {{ e.pct }} por ciento">
        <title>{{ e.descripcion }}: {{ kg(e.real) }} kg de {{ kg(e.prevista) }} kg previstos ({{ e.pct }} %). Permitido {{ kg(e.lo) }} a {{ kg(e.hi) }} kg.</title>
        <rect x="0" y="4" width="300" height="14" rx="4" fill="var(--track)"/>
        <rect x="{{ e.x(e.lo) }}" y="4" width="{{ e.x(e.hi) - e.x(e.lo) }}" height="14" fill="var(--band)"/>
        {% if e.real %}<rect x="0" y="7" width="{{ [e.x(e.real), 4]|max }}" height="8" rx="4" fill="{{ 'var(--oxide)' if e.pasa else 'var(--field)' }}"/>{% endif %}
        <rect x="{{ e.x(e.prevista) - 1 }}" y="1" width="2" height="20" fill="var(--ink)"/>
      </svg>
      {% if e.pasa %}<div class="warn">⚠ Supera el máximo permitido</div>{% endif %}
    </div>
  {% endfor %}
  {% endif %}

  {% if g.clima %}
  <h2>Tiempo en {{ g.localidad|capitalize }}</h2>
  <p class="hint">Máxima y mínima. Con {{ calor_c }} °C o más, los animales comen menos.</p>
  <div class="days">{% for d in g.clima %}<div><span>{{ dia(d.fecha) }}</span>
    <b class="{{ 'heat' if d.tmax >= calor_c else '' }}">{{ '%.0f'|format(d.tmax) }}°{% if d.tmax >= calor_c %} ⚠{% endif %}</b>
    <span>mín {{ '%.0f'|format(d.tmin) }}°</span></div>{% endfor %}</div>
  {% endif %}

  <h2>Silos</h2>
  {% if not etapas and g.programa %}<p class="hint">Madres: cada silo lleva su pienso.</p>{% endif %}
  <ul class="plain">{% for s in g.silos %}{% set piensos = g.programa|selectattr('silo', 'equalto', s.silo)|map(attribute='pienso')|list %}
    <li><span>Silo {{ s.silo }}{% if piensos and not etapas %} · {{ piensos|join(' o ') }}{% endif %}</span><span>{{ kg(s.capacidad) }} kg</span></li>
    {% else %}<li><span class="soft">Sin silos en Brain.</span></li>{% endfor %}</ul>

  <h2>Pedidos desde el reloj</h2>
  <ul class="plain">{% for p in g.pedidos[:5] %}<li><span>Pedido {{ p.ids }} · {{ p.piensos|join(' + ') }}</span><span>{{ kg(p.kilos) }} kg · {{ fecha_corta(p.ts) }}</span></li>
    {% else %}<li><span class="soft">Ninguno todavía. Pídelo hablando al reloj.</span></li>{% endfor %}</ul>
{% endif %}
  <footer>{% if actualizado %}Datos de Brain del {{ actualizado }}.{% else %}Aún no hay datos de Brain.{% endif %}
    Los días son una estimación con el consumo medio desde la entrada del lote.</footer>
</main></body></html>"""
