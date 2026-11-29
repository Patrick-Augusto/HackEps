"""Copies Brain data into SQLite every few minutes, so the dashboard can cross it with /agent turns.

Reads Brain with the GET helpers from app.py; the only write is prevision.verificar after a good snapshot,
which may create one reminder per farm per day (docs/SDD_PREVISION.md §7), never a pedido. Current-state
tables are replaced each run; program_history keeps every snapshot of Prevista/Real. PREVISION_OFF=1 stops alerts.
Usage: .venv/bin/python tools/unoq/collector.py [--once]   (DB: $HACKEPS_DB, period: $COLLECT_EVERY_S)
"""
import os
import sqlite3
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import app  # noqa: E402
import insights  # noqa: E402
import prevision  # noqa: E402

DB = os.environ.get("HACKEPS_DB", os.path.expanduser("~/hackeps-data/hackeps.db"))
EVERY_S = int(os.environ.get("COLLECT_EVERY_S", "1800"))
# Brain answers the watch's agent calls and ours on the same pipe: a burst of snapshot calls
# during a conversation pushed one /agent turn to 23 s and the watch gave up. So the collector
# only talks to Brain while nobody has talked to the watch for QUIET_S, one farm at a time.
QUIET_S = int(os.environ.get("COLLECT_QUIET_S", "180"))
PAUSE_S = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS farms (granja TEXT PRIMARY KEY, nombre TEXT, localidad TEXT, tipo TEXT, vigente INTEGER);
CREATE TABLE IF NOT EXISTS lots (granja TEXT, lote TEXT, cantidad INTEGER, activo INTEGER, fecha_entrada TEXT);
CREATE TABLE IF NOT EXISTS silos (granja TEXT, silo TEXT, capacidad REAL);
CREATE TABLE IF NOT EXISTS piensos (pienso TEXT, descripcion TEXT, etapa INTEGER, medicado INTEGER, principal INTEGER);
CREATE TABLE IF NOT EXISTS program (granja TEXT, etapa TEXT, silo TEXT, pienso TEXT, descripcion TEXT,
                                    prevista REAL, real REAL, desvio REAL, desvio_inf REAL);
CREATE TABLE IF NOT EXISTS program_history (ts REAL, granja TEXT, etapa TEXT, silo TEXT, pienso TEXT, prevista REAL, real REAL);
CREATE TABLE IF NOT EXISTS reminders (reminder_id TEXT PRIMARY KEY, text TEXT, scheduled_at TEXT, status TEXT,
                                      tone TEXT, shown_at TEXT, dismissed_at TEXT);
CREATE TABLE IF NOT EXISTS aux_clima (localidad TEXT, fecha TEXT, tmax REAL, tmin REAL, ts REAL);
CREATE TABLE IF NOT EXISTS collector_runs (ts REAL, ok INTEGER, seconds REAL, error TEXT);
-- Prevision (docs/SDD_PREVISION.md §5): niveles del panel, pre-ordenes y un alerta por granja y dia (I7).
CREATE TABLE IF NOT EXISTS silo_nivel (ts REAL NOT NULL, granja TEXT NOT NULL, silo TEXT NOT NULL,
                                       kg REAL NOT NULL, origen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS preorden (id INTEGER PRIMARY KEY, ts REAL NOT NULL, granja TEXT NOT NULL,
                                     lineas TEXT NOT NULL, kilos REAL NOT NULL, dias_hasta_vacio REAL,
                                     fecha_entrega TEXT, estado TEXT NOT NULL, reminder_id TEXT, pedido_id TEXT);
CREATE TABLE IF NOT EXISTS alerta (dia TEXT NOT NULL, granja TEXT NOT NULL, ts REAL NOT NULL, reminder_id TEXT,
                                   preorden_id INTEGER, PRIMARY KEY (dia, granja));
"""


def wait_for_quiet(con):
    while True:
        last = con.execute("SELECT MAX(ts) FROM turns").fetchone()[0] if has_turns(con) else None
        idle = time.time() - (last or 0)
        if idle >= QUIET_S:
            return
        time.sleep(QUIET_S - idle + 1)


def has_turns(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE name='turns'").fetchone() is not None


def snapshot(con):
    wait_for_quiet(con)
    farms = app.get_farms(vigente_only=False)["farms"]
    per_farm = {}
    for f in farms:
        time.sleep(PAUSE_S)
        wait_for_quiet(con)  # ponytail: a turn that starts mid-farm still overlaps ~3 calls; fine at this rate
        per_farm[f["Granja"]] = (app.get_farm_lots(f["Granja"])["lots"],
                                 app.get_farm_silos(f["Granja"])["silos"],
                                 app.get_farm_program(f["Granja"])["program"]["rows"])
    piensos = app.get_piensos()["piensos"]
    reminders = app.list_reminders(include_closed=True, limit=200)["reminders"]
    return farms, per_farm, piensos, reminders


def store(con, now, farms, per_farm, piensos, reminders):
    for table in ("farms", "lots", "silos", "piensos", "program", "reminders"):
        con.execute("DELETE FROM " + table)
    con.executemany("INSERT INTO farms VALUES (?,?,?,?,?)",
                    [(f["Granja"], f["Nombre"], f["Localidad"], f["TipoGranja"], int(f["Vigente"])) for f in farms])
    con.executemany("INSERT INTO piensos VALUES (?,?,?,?,?)",
                    [(p["Pienso"], p["Descripcion"], p["Etapa"], int(p["Medicado"]), int(p["Principal"])) for p in piensos])
    con.executemany("INSERT INTO reminders VALUES (?,?,?,?,?,?,?)",
                    [(r["reminder_id"], r.get("text"), r.get("scheduled_at"), r.get("status"), r.get("tone"),
                      r.get("shown_at"), r.get("dismissed_at")) for r in reminders])
    for granja, (lots, silos, rows) in per_farm.items():
        con.executemany("INSERT INTO lots VALUES (?,?,?,?,?)",
                        [(granja, l["Lote"], l["Cantidad"], int(l["Estado"] is True), l["FechaEntrada"]) for l in lots])
        con.executemany("INSERT INTO silos VALUES (?,?,?)", [(granja, str(s["Silo"]), s["Capacidad"]) for s in silos])
        # ENGORDE rows have Etapa, MADRES rows have Silo; keep both, whichever is present.
        prog = [(granja, r.get("Etapa"), r.get("Silo") and str(r["Silo"]), r.get("Pienso"), r.get("Descripcion"),
                 r.get("Prevista"), r.get("Real"), r.get("Desvio"), r.get("DesvioInf")) for r in rows]
        con.executemany("INSERT INTO program VALUES (?,?,?,?,?,?,?,?,?)", prog)
        con.executemany("INSERT INTO program_history VALUES (?,?,?,?,?,?,?)",
                        [(now, p[0], p[1], p[2], p[3], p[5], p[6]) for p in prog])


def store_weather(con, now):
    """Open-Meteo (free, no key) for each Brain Localidad. Not Brain, so no quiet wait; a failure keeps the old rows."""
    filas = []
    for localidad, (lat, lon) in insights.COORDS.items():
        r = app.requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
            "latitude": lat, "longitude": lon, "daily": "temperature_2m_max,temperature_2m_min",
            "forecast_days": 3, "timezone": "Europe/Madrid"})
        r.raise_for_status()
        d = r.json()["daily"]
        filas += [(localidad, f, tx, tn, now) for f, tx, tn in zip(d["time"], d["temperature_2m_max"], d["temperature_2m_min"])]
    with con:
        con.execute("DELETE FROM aux_clima")
        con.executemany("INSERT INTO aux_clima VALUES (?,?,?,?,?)", filas)


def run_once():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    start = time.time()
    try:
        store_weather(con, start)
    except Exception as error:
        print("weather failed: %r" % error, flush=True)
    try:
        data = snapshot(con)  # all Brain calls first: a failure leaves the old snapshot intact
        with con:
            store(con, start, *data)
            con.execute("INSERT INTO collector_runs VALUES (?,?,?,NULL)", (start, 1, time.time() - start))
        print("snapshot ok: %d farms, %d reminders" % (len(data[0]), len(data[3])), flush=True)
        try:  # own try: an alert failure never turns the good snapshot into ok=0
            api = {"create_reminder": app.create_reminder, "list_reminders": app.list_reminders}
            for r in prevision.verificar(datetime.now(), api, DB, quiet=lambda: wait_for_quiet(con)):
                print("prevision %(granja)s: %(estado)s %(motivo)s" % r, flush=True)
        except Exception as error:
            print("prevision failed: %r" % error, flush=True)
    except Exception as error:
        with con:
            con.execute("INSERT INTO collector_runs VALUES (?,?,?,?)", (start, 0, time.time() - start, repr(error)[:300]))
        print("snapshot failed: %r" % error, flush=True)
    finally:
        con.close()


if __name__ == "__main__":
    while True:
        run_once()
        if "--once" in sys.argv:
            break
        time.sleep(EVERY_S)
