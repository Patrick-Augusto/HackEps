"""Prevision de pienso (docs/SDD_PREVISION.md §10). P0: I/O de pre-ordenes; P1: motor de estoque; P2: pre-orden; P3: job de alerta."""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

import requests

import insights
import prevision
from tests.fakes import FakeHTTPError, fake_pp_api, load_snapshot
from PedidoPienso.pp_rules import validate_pedido
from tools.unoq import collector
from tools.unoq.collector import SCHEMA, store

LINEAS = [{"Silo": "1", "Pienso": "CC-21", "Kilos": "5000"}]


class PreordenIOTest(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        with sqlite3.connect(self.db) as con:
            con.executescript(SCHEMA)
            con.execute("INSERT INTO farms VALUES ('0001', 'Los Almendros', 'LLEIDA', 'ENGORDE', 1)")
            con.executemany("INSERT INTO preorden (ts, granja, lineas, kilos, dias_hasta_vacio, estado) "
                            "VALUES (?,?,?,?,?,?)",
                            [(1, "0001", json.dumps(LINEAS), 5000, 3.0, "pendiente"),
                             (2, "0001", json.dumps(LINEAS), 5000, 1.8, "pendiente"),
                             (3, "0002", "[]", 6000, 0.5, "descartada"),
                             (4, "0002", "[]", 6000, None, "pendiente")])
        con.close()

    def test_schema_crea_tablas(self):
        with sqlite3.connect(self.db) as con:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            con.execute("INSERT INTO alerta (dia, granja, ts) VALUES ('2026-11-29', '0001', 1)")
            with self.assertRaises(sqlite3.IntegrityError):  # I7: uno por granja y dia
                con.execute("INSERT INTO alerta (dia, granja, ts) VALUES ('2026-11-29', '0001', 2)")
        con.close()
        self.assertLessEqual({"silo_nivel", "preorden", "alerta"}, names)

    def test_pendiente_mas_urgente_con_contrato_congelado(self):
        p = prevision.preorden_pendiente(self.db)
        self.assertEqual(p, {"id": 2, "granja": "0001", "nombre": "Los Almendros", "lineas": LINEAS,
                             "kilos": 5000, "dias_hasta_vacio": 1.8})

    def test_marcar(self):
        self.assertTrue(prevision.preorden_marcar(self.db, 2, "aceptada", 1234))
        self.assertEqual(prevision.preorden_pendiente(self.db)["id"], 1)
        prevision.preorden_marcar(self.db, 1, "descartada")
        p = prevision.preorden_pendiente(self.db)
        self.assertEqual((p["id"], p["nombre"], p["dias_hasta_vacio"]), (4, None, None))  # NULL al final
        prevision.preorden_marcar(self.db, 4, "caducada")
        self.assertIsNone(prevision.preorden_pendiente(self.db))
        with sqlite3.connect(self.db) as con:
            self.assertEqual(con.execute("SELECT estado, pedido_id FROM preorden WHERE id = 2").fetchone(),
                             ("aceptada", "1234"))
        con.close()
        self.assertFalse(prevision.preorden_marcar(self.db, 99, "caducada"))

    def test_marcar_solo_pendiente_y_de_la_granja(self):
        """id/granja vienen del estado del cliente (/agent): nunca reabre ni toca otra granja."""
        self.assertFalse(prevision.preorden_marcar(self.db, 3, "aceptada", 555))  # descartada: no se reabre
        self.assertFalse(prevision.preorden_marcar(self.db, 4, "aceptada", 555, granja="0001"))  # es de la 0002
        self.assertTrue(prevision.preorden_marcar(self.db, 2, "aceptada", 1234, granja="0001"))
        self.assertFalse(prevision.preorden_marcar(self.db, 2, "pendiente"))  # ya aceptada: no vuelve a pendiente
        self.assertFalse(prevision.preorden_marcar(self.db, 2, "descartada", granja="0001"))
        with sqlite3.connect(self.db) as con:
            self.assertEqual(con.execute("SELECT id, estado, pedido_id FROM preorden ORDER BY id").fetchall(),
                             [(1, "pendiente", None), (2, "aceptada", "1234"), (3, "descartada", None),
                              (4, "pendiente", None)])
        con.close()
        with self.assertRaises(ValueError):
            prevision.preorden_marcar(self.db, 1, "creada")

    def test_sin_base(self):
        self.assertIsNone(prevision.preorden_pendiente(os.path.join(tempfile.mkdtemp(), "no.db")))

    def test_fake_api(self):
        self.assertNotIn("preorden_pendiente", fake_pp_api())
        api = fake_pp_api(preorden={"id": 7, "granja": "0001", "nombre": "Los Almendros", "lineas": LINEAS,
                                    "kilos": 5000, "dias_hasta_vacio": 1.8})
        self.assertEqual(api["preorden_pendiente"]()["id"], 7)
        api["preorden_marcar"](7, "descartada")
        self.assertIsNone(api["preorden_pendiente"]())
        self.assertEqual(api["marcadas"], [(7, "descartada", None, None)])


DOMINGO = datetime(2026, 11, 29, 0, 30)  # ejemplo §6


def kg_dia_0001():
    d = load_snapshot()  # copia de Brain del 28/11: 14550 kg reales / 131 dias del lote 03
    return prevision.consumo_diario({"info": insights.lote(d["lots"]["0001"], d["program"]["0001"]["rows"],
                                                           date(2026, 11, 28))})


def silos_0001(kgs, ts):
    return [{"silo": s, "capacidad": c, "ts": ts, "kg": kg} for s, c, kg in zip("123", (12000, 9000, 10000), kgs)]


class MotorTest(unittest.TestCase):
    def test_consumo_diario(self):
        self.assertAlmostEqual(kg_dia_0001(), 14550 / 131)
        d = load_snapshot()
        for g in ("0002", "0003", "0004"):  # varios lotes, madres, sin lote -> no elegible (D5)
            self.assertIsNone(prevision.consumo_diario({"info": insights.lote(d["lots"][g], d["program"][g]["rows"])}))
        self.assertIsNone(prevision.consumo_diario({"info": None}))

    def test_estoque(self):
        kg_dia, ts = kg_dia_0001(), DOMINGO.timestamp()
        self.assertEqual(prevision.estoque_hoy(silos_0001((300, 200, 100), ts), [], kg_dia, DOMINGO),
                         {"1": 300, "2": 200, "3": 100})
        # 2 dias despues: consumo repartido por capacidad (12/31, 9/31, 10/31) + entrega en el silo 1
        ahora = datetime(2026, 12, 1, 0, 30)
        entregas = [{"fecha_entrega": "20261130", "silos": {"1": 5000}},
                    {"fecha_entrega": "20261129", "silos": {"1": 999}},   # mismo dia del punto: ya contada
                    {"fecha_entrega": "20261202", "silos": {"2": 999}}]   # futura: aun no
        e = prevision.estoque_hoy(silos_0001((3000, 2000, 50), ts), entregas, kg_dia, ahora)
        self.assertAlmostEqual(e["1"], 3000 + 5000 - kg_dia * 2 * 12 / 31)
        self.assertAlmostEqual(e["2"], 2000 - kg_dia * 2 * 9 / 31)
        self.assertEqual(e["3"], 0)  # 50 - 71,7: nunca negativo
        sin = silos_0001((300, 200, 100), ts)
        sin[2].update(ts=None, kg=None)
        self.assertIsNone(prevision.estoque_hoy(sin, [], kg_dia, DOMINGO)["3"])  # sin punto -> sin datos

    def test_ultimos_puntos(self):
        db = os.path.join(tempfile.mkdtemp(), "t.db")
        with sqlite3.connect(db) as con:
            con.executescript(SCHEMA)
            con.executemany("INSERT INTO silos VALUES (?,?,?)", [("0001", "1", 12000), ("0001", "2", 9000)])
            con.executemany("INSERT INTO silo_nivel VALUES (?,?,?,?,?)",
                            [(1, "0001", "1", 500, "manual"), (2, "0001", "1", 300, "manual")])
        con.close()
        self.assertEqual(prevision.ultimos_puntos("0001", db),
                         [{"silo": "1", "capacidad": 12000, "ts": 2, "kg": 300},
                          {"silo": "2", "capacidad": 9000, "ts": None, "kg": None}])

    def test_alerta_umbral(self):
        kg_dia = kg_dia_0001()
        self.assertEqual(prevision.plazo_entrega(DOMINGO), 1)  # domingo -> lunes 30/11
        self.assertEqual(round(prevision.dias_hasta_vacio(600, kg_dia), 1), 5.4)
        self.assertFalse(prevision.debe_alertar(prevision.dias_hasta_vacio(600, kg_dia), 1))
        self.assertEqual(round(prevision.dias_hasta_vacio(200, kg_dia), 1), 1.8)
        self.assertTrue(prevision.debe_alertar(prevision.dias_hasta_vacio(200, kg_dia), 1))
        self.assertTrue(prevision.debe_alertar(2, 1))  # limite incluido
        viernes = prevision.plazo_entrega(datetime(2026, 11, 27, 14, 0))
        self.assertEqual((prevision.plazo_entrega(datetime(2026, 11, 27, 12, 0)), viernes), (3, 4))  # lunes / martes
        self.assertTrue(prevision.debe_alertar(prevision.dias_hasta_vacio(500, kg_dia), viernes))  # 4,5 <= 5

    def test_serie_14d(self):
        s = prevision.serie_14d(300, 100, [{"fecha_entrega": "20261201", "silos": {"1": 5000, "2": 1000}}], DOMINGO)
        self.assertEqual(len(s), 14)
        self.assertEqual(s[:5], [{"fecha": "2026-11-29", "kg": 300}, {"fecha": "2026-11-30", "kg": 200},
                                 {"fecha": "2026-12-01", "kg": 6100}, {"fecha": "2026-12-02", "kg": 6000},
                                 {"fecha": "2026-12-03", "kg": 5900}])
        self.assertEqual(prevision.serie_14d(150, 100, [], DOMINGO)[2:4],
                         [{"fecha": "2026-12-01", "kg": 0}, {"fecha": "2026-12-02", "kg": 0}])  # nunca < 0

    def test_entregas_reloj_dedupe_y_en_camino(self):
        db = os.path.join(tempfile.mkdtemp(), "t.db")
        pedido = {"Granja": "0001", "FechaPedido": "20261130", "LoteGranja": "03",
                  "Lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "3000", "Silo": "1"},
                                                                 {"Kilos": "2000", "Silo": "2"}]}]}
        otro = dict(pedido, FechaPedido="20261201", Lineas=[{"Pienso": "CC-31", "LineasPienso": [{"Kilos": "6000",
                                                                                                   "Silo": "3"}]}])

        def estado(creados, pedidos):
            return json.dumps({"ModelParms": {"Creados": [{"pedido_id": i, "kilos_totales": 1} for i in creados],
                                              "Pedido": pedidos}})
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE turns (ts REAL, reply TEXT, state_json TEXT, delete_conversation INTEGER)")
            con.executemany("INSERT INTO turns VALUES (?,?,?,?)", [
                (1, "Creados: 58. Faltan 1 pedidos. ¿Lo intento otra vez?", estado([58], [pedido, otro]), 0),
                (2, "Pedidos 58, 59 creados", estado([58, 59], [pedido, otro]), 1),
                (3, "Pedido 58 creado", estado([58], [pedido]), 1)])  # anuncio repetido: mismo id
        con.close()
        pedidos = insights.pedidos_reloj(db=db)
        self.assertEqual([p["ids"] for p in pedidos], ["58", "59"])  # el 58 una vez (el mas reciente); el reintento cae
        e = prevision.entregas_reloj("0001", db)
        self.assertEqual(sorted((x["pedido_id"], x["fecha_entrega"], x["silos"]) for x in e),
                         [(58, "20261130", {"1": 3000, "2": 2000}), (59, "20261201", {"3": 6000})])
        self.assertTrue(prevision.en_camino(e, DOMINGO))
        self.assertTrue(prevision.en_camino(e, datetime(2026, 12, 1, 10)))  # el 59 llega hoy
        self.assertFalse(prevision.en_camino(e, datetime(2026, 12, 2, 10)))
        self.assertEqual(prevision.entregas_reloj("0002", db), [])


def snapshot_db(data=None):
    """SQLite del colector (collector.store) con la copia de Brain: lo que ve el UNO Q."""
    d = data or load_snapshot()
    db = os.path.join(tempfile.mkdtemp(), "t.db")
    with sqlite3.connect(db) as con:
        con.executescript(SCHEMA)
        store(con, 1, d["farms"], {g: (d["lots"][g], d["silos"][g], d["program"][g]["rows"]) for g in d["lots"]},
              d["piensos"], [])
    con.close()
    return db


class PreordenTest(unittest.TestCase):
    def setUp(self):
        self.kg_dia, self.api = kg_dia_0001(), prevision.brain_snapshot(snapshot_db())

    def test_ejemplo_0001(self):
        # §6: 600 kg (300/200/100) o 200 kg en total -> 800 kg de 7 dias sube a 5000 de CC-21 en el silo 1
        for kgs in ((300, 200, 100), (100, 50, 50)):
            estoque = dict(zip("123", kgs))
            pre, motivo = prevision.preorden_motivo("0001", estoque, self.kg_dia, self.api, DOMINGO)
            self.assertIsNone(motivo)
            self.assertEqual(pre, {"lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000", "Silo": "1"}]}],
                                   "kilos": 5000})
        self.assertEqual(prevision.preorden("0001", estoque, self.kg_dia, self.api, DOMINGO)["kilos"], 5000)
        # 7000 kg > 5900 de la etapa 2 -> techo 5900; libre el lunes, de mayor a menor (silo 2 lleno hasta su capacidad)
        pre = prevision.preorden("0001", {"1": 9000, "2": 4000, "3": 6000}, 1000, self.api, DOMINGO)
        self.assertEqual(pre["kilos"], 5900)
        self.assertEqual(pre["lineas"][0]["LineasPienso"], [{"Kilos": "5290", "Silo": "2"}, {"Kilos": "610", "Silo": "3"}])  # 9000 - 4000 + 1000 * 9/31

    def test_no_cabe(self):
        # silos casi llenos el dia de entrega -> no cabe el minimo
        pre, motivo = prevision.preorden_motivo("0001", {"1": 11000, "2": 8000, "3": 9000}, self.kg_dia, self.api, DOMINGO)
        self.assertIsNone(pre)
        self.assertIn("no cabe un pedido", motivo)
        # ultima etapa casi al maximo (sin etapa siguiente): admite 3000 kg -> None con motivo
        d = load_snapshot()
        for r, real in zip(d["program"]["0001"]["rows"], (5450, 12000, 22000, 48000)):
            r["Real"] = real
        api = prevision.brain_snapshot(snapshot_db(d))
        pre, motivo = prevision.preorden_motivo("0001", {"1": 100, "2": 50, "3": 50}, self.kg_dia, api, DOMINGO)
        self.assertEqual((pre, motivo), (None, "no cabe un pedido: solo caben 3000 kg"))
        # etapa 2 sin el minimo y sin sitio para 5000: sugerencia mixta (PP-10b) -> fuera de alcance
        d = load_snapshot()
        d["program"]["0001"]["rows"][1].update(Desvio=10.0, DesvioInf=0.0)
        api = prevision.brain_snapshot(snapshot_db(d))
        pre, motivo = prevision.preorden_motivo("0001", {"1": 100, "2": 50, "3": 50}, self.kg_dia, api, DOMINGO)
        self.assertIsNone(pre)
        self.assertIn("mixto", motivo)

    def test_no_elegibles(self):
        d = load_snapshot()
        for g in ("0002", "0003"):  # varios lotes, madres (D5)
            kg_dia = prevision.consumo_diario({"info": insights.lote(d["lots"][g], d["program"][g]["rows"])})
            silos = {str(s["Silo"]): 0 for s in d["silos"][g]}
            pre, motivo = prevision.preorden_motivo(g, silos, kg_dia, self.api, DOMINGO)
            self.assertIsNone(pre)
            self.assertIn("no elegible", motivo)
            # aunque llegara un kg_dia, validate_pedido no da etapa (lote a elegir / madres)
            self.assertIn("no elegible", prevision.preorden_motivo(g, silos, 100, self.api, DOMINGO)[1])
        self.assertEqual(prevision.preorden_motivo("0001", {"1": 100, "2": None, "3": 50}, self.kg_dia, self.api,
                                                   DOMINGO), (None, "sin datos de nivel"))

    def test_adaptador_convierte_bools(self):
        fake = fake_pp_api()
        for nombre, args in (("get_farms", ()), ("get_farm", ("0001",)), ("get_farm_lots", ("0001",)),
                             ("get_farm_silos", ("0001",)), ("get_piensos", ())):
            self.assertEqual(self.api[nombre](*args), fake[nombre](*args), nombre)  # mismas formas que Brain
        prog = self.api["get_farm_program"]("0001")["program"]
        self.assertEqual(prog["program_type"], "ENGORDE")
        self.assertEqual(prog["rows"], fake["get_farm_program"]("0001")["program"]["rows"])
        self.assertEqual(len(self.api["get_farms"](vigente_only=True)["farms"]),
                         len(fake["get_farms"](vigente_only=True)["farms"]))
        # sin convertir (Vigente/Estado = 1 como en SQLite) validate_pedido rechaza la granja: `1 is True` es False
        crudo = dict(self.api, get_farm=lambda g: {"farm": dict(self.api["get_farm"](g)["farm"], Vigente=1)})
        pedido = [{"Granja": "0001", "Lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000", "Silo": "1"}]}]}]
        self.assertTrue(validate_pedido(pedido, self.api, DOMINGO)["ok"])
        self.assertEqual(validate_pedido(pedido, crudo, DOMINGO)["problem"]["code"], "FARM_NOT_VIGENTE")
        crudo = dict(self.api, get_farm_lots=lambda g: {"lots": [dict(l, Estado=int(l["Estado"]))
                                                                 for l in self.api["get_farm_lots"](g)["lots"]]})
        self.assertEqual(validate_pedido(pedido, crudo, DOMINGO)["problem"]["code"], "NO_ACTIVE_LOT")


DIEZ = datetime(2026, 11, 29, 10, 0)  # domingo antes de las 13:00: entrega el lunes, plazo 1


class FakeReminders:
    """create_reminder/list_reminders de app.py. modo: None ok, "error" HTTP 500, "timeout" (se crea igual
    si crea_en_timeout: la respuesta se perdio)."""
    def __init__(self, modo=None, crea_en_timeout=False):
        self.modo, self.crea_en_timeout, self.creados, self.quiet = modo, crea_en_timeout, [], 0

    def api(self):
        return {"create_reminder": self.create_reminder, "list_reminders": self.list_reminders}

    def create_reminder(self, text, scheduled_at, tone="tono1", metadata=None):
        if self.modo == "error":
            raise FakeHTTPError(500)
        r = {"reminder_id": "r%d" % (len(self.creados) + 1), "text": text, "scheduled_at": scheduled_at,
             "tone": tone, "metadata": metadata}
        if self.modo == "timeout":
            if self.crea_en_timeout:
                self.creados.append(r)
            raise requests.Timeout()
        self.creados.append(r)
        return {"reminder": r}

    def list_reminders(self, include_closed=False, limit=10):
        return {"count": len(self.creados), "reminders": self.creados}


class TextoTest(unittest.TestCase):
    def test_formato_y_limite(self):
        dos = [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "3000", "Silo": "2"}, {"Kilos": "2500", "Silo": "3"}]}]
        self.assertEqual(prevision._texto("El Encinar", 1.8, dos),
                         "El Encinar: sin pienso en 1 día. Pedido: 5500 kg CC-21 silos 2+3. BOOT confirma, PWR rechaza.")
        largo = prevision._texto("X" * 300, 3, dos)
        self.assertEqual(len(largo), 120)  # solo se recorta el nombre: el resumen y la marca quedan
        self.assertTrue(largo.endswith("silos 2+3. BOOT confirma, PWR rechaza."))
        self.assertIn(prevision.MARCA_BOOT, largo)


class VerificarTest(unittest.TestCase):
    def setUp(self):
        self.db = snapshot_db()
        self.nivel((100, 50, 50))  # 200 kg en total -> 1,8 dias <= plazo 1 + 1 (§6)

    def nivel(self, kgs, ts=None):
        with sqlite3.connect(self.db) as con:
            con.executemany("INSERT INTO silo_nivel VALUES (?,?,?,?,'manual')",
                            [(ts or DIEZ.timestamp(), "0001", s, kg) for s, kg in zip("123", kgs)])
        con.close()

    def q(self, sql):
        with sqlite3.connect(self.db) as con:
            rows = con.execute(sql).fetchall()
        con.close()
        return rows

    def r0001(self, res):
        return next(r for r in res if r["granja"] == "0001")

    def test_verificar_idempotente(self):
        brain = FakeReminders()
        r = self.r0001(prevision.verificar(DIEZ, brain.api(), self.db, quiet=lambda: setattr(brain, "quiet", 1)))
        self.assertEqual((r["estado"], r["reminder_id"], r["dias_hasta_vacio"], r["plazo"]), ("alerta", "r1", 1.8, 1))
        self.assertEqual(brain.quiet, 1)  # ventana de silencio justo antes de Brain
        (c,) = brain.creados
        self.assertEqual((c["scheduled_at"], c["tone"], c["metadata"]),
                         ("2026-11-29 10:02", "tono2", {"tipo": "prevision", "preorden": r["preorden_id"]}))
        self.assertEqual(c["text"], "Los Almendros: sin pienso en 1 día. Pedido: 5000 kg CC-21 silo 1. "
                                    "BOOT confirma, PWR rechaza.")
        self.assertLessEqual(len(c["text"]), 120)
        pre = prevision.preorden_pendiente(self.db)
        self.assertEqual((pre["id"], pre["lineas"], pre["kilos"]),
                         (r["preorden_id"], [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000", "Silo": "1"}]}],
                          5000))
        r = self.r0001(prevision.verificar(DIEZ.replace(hour=15), brain.api(), self.db))
        self.assertEqual((r["estado"], r["motivo"]), ("alerta", "ya avisada hoy"))
        self.assertEqual(len(brain.creados), 1)  # I7
        self.assertEqual(self.q("SELECT dia, granja, reminder_id FROM alerta"), [("2026-11-29", "0001", "r1")])
        self.assertEqual(self.q("SELECT reminder_id FROM preorden"), [("r1",)])

    def test_brain_falla_y_timeout(self):
        brain = FakeReminders("error")
        with self.assertLogs("prevision"):
            r = self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))
        self.assertEqual((r["estado"], r["motivo"]), ("error", "Brain falló"))  # sin repr: el detalle va al log
        self.assertEqual(self.q("SELECT * FROM alerta"), [])  # reserva borrada
        pid = r["preorden_id"]
        brain.modo = "timeout"  # la lista confirma que no esta: tampoco se creo -> reserva borrada
        r = self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))
        self.assertEqual((r["estado"], r["preorden_id"]), ("error", pid))  # misma pre-orden pendiente
        self.assertEqual(self.q("SELECT * FROM alerta"), [])
        brain.crea_en_timeout = True  # timeout pero Brain si lo creo -> se encuentra por metadata.preorden
        r = self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))
        self.assertEqual((r["estado"], r["reminder_id"], r["preorden_id"]), ("alerta", "r1", pid))
        brain.modo = None
        prevision.verificar(DIEZ, brain.api(), self.db)
        self.assertEqual(len(brain.creados), 1)  # no se reenvia
        self.assertEqual(self.q("SELECT id, estado FROM preorden"), [(pid, "pendiente")])
        self.assertEqual(self.q("SELECT reminder_id, preorden_id FROM alerta"), [("r1", pid)])

    def test_timeout_sin_lista_deja_la_reserva(self):
        """Timeout y list_reminders tambien falla: no se sabe si se creo -> la reserva queda, hoy no se reenvia."""
        brain = FakeReminders("timeout", crea_en_timeout=True)
        api = dict(brain.api(), list_reminders=mock.Mock(side_effect=requests.Timeout()))
        with self.assertLogs("prevision"):
            r = self.r0001(prevision.verificar(DIEZ, api, self.db))
        self.assertEqual((r["estado"], r["reminder_id"]), ("error", None))
        self.assertEqual(self.q("SELECT reminder_id, preorden_id FROM alerta"), [(None, r["preorden_id"])])
        brain.modo = None
        r = self.r0001(prevision.verificar(DIEZ.replace(hour=15), brain.api(), self.db))
        self.assertEqual(r["motivo"], "ya avisada hoy")
        self.assertEqual(len(brain.creados), 1)  # sin duplicado

    def test_carrera_reserva_antes_de_tocar_preordenes(self):
        """Otro proceso reserva alerta(dia, granja) mientras este calcula: no caduca ni crea pre-ordenes."""
        with sqlite3.connect(self.db) as con:  # pendiente vieja que ya no valida: sin la reserva se caducaria
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, estado) VALUES (1, '0001', ?, 5000, "
                        "'pendiente')", (json.dumps([{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000",
                                                                                          "Silo": "9"}]}]),))
        con.close()
        original = prevision.preorden_motivo

        def otro_proceso_reserva(*args):
            prevision._sql(self.db, "INSERT INTO alerta (dia, granja, ts, preorden_id) VALUES "
                                    "('2026-11-29', '0001', 1, 1)")
            return original(*args)
        brain = FakeReminders()
        with mock.patch.object(prevision, "preorden_motivo", otro_proceso_reserva):
            r = self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))
        self.assertEqual((r["motivo"], r["preorden_id"]), ("ya avisada hoy", None))
        self.assertEqual(self.q("SELECT id, estado FROM preorden"), [(1, "pendiente")])
        self.assertEqual(self.q("SELECT preorden_id FROM alerta"), [(1,)])
        self.assertEqual(brain.creados, [])

    def test_preorden_caducada(self):
        with sqlite3.connect(self.db) as con:  # pendiente vieja que ya no valida (silo inexistente)
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, estado) VALUES (1, '0001', ?, 5000, "
                        "'pendiente')", (json.dumps([{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000",
                                                                                          "Silo": "9"}]}]),))
        con.close()
        r = self.r0001(prevision.verificar(DIEZ, FakeReminders().api(), self.db))
        self.assertEqual(self.q("SELECT id, estado FROM preorden ORDER BY id"),
                         [(1, "caducada"), (r["preorden_id"], "pendiente")])

    def test_em_transito(self):
        with sqlite3.connect(self.db) as con:  # pre-orden aceptada con entrega manana
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, fecha_entrega, estado) "
                        "VALUES (1, '0001', '[]', 5000, '20261130', 'aceptada')")
        con.close()
        brain = FakeReminders()
        self.assertEqual(self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))["estado"], "en camino")
        self.q("UPDATE preorden SET fecha_entrega = '20261128'")  # ya entregada: no cuenta
        estado = json.dumps({"ModelParms": {"Creados": [{"pedido_id": 58, "kilos_totales": 5000}], "Pedido": [
            {"Granja": "0001", "FechaPedido": "20261130",
             "Lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000", "Silo": "1"}]}]}]}})
        with sqlite3.connect(self.db) as con:  # pedido del reloj, anunciado dos veces (dedupe por pedido_id)
            con.execute("CREATE TABLE turns (ts REAL, reply TEXT, state_json TEXT, delete_conversation INTEGER)")
            con.executemany("INSERT INTO turns VALUES (?,?,?,1)", [(1, "Pedido 58 creado", estado),
                                                                   (2, "Pedido 58 creado", estado)])
        con.close()
        self.assertEqual(self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))["estado"], "en camino")
        self.assertEqual(brain.creados, [])

    def test_janela(self):
        brain = FakeReminders()
        r = self.r0001(prevision.verificar(DOMINGO, brain.api(), self.db))  # 00:30
        self.assertEqual((r["estado"], r["motivo"]), ("alerta", "fuera de horario"))
        self.assertEqual((brain.creados, self.q("SELECT * FROM alerta")), ([], []))
        self.assertEqual(self.r0001(prevision.verificar(DIEZ, brain.api(), self.db))["reminder_id"], "r1")

    def test_estados_y_off(self):
        res = {r["granja"]: r["estado"] for r in prevision.verificar(DIEZ, FakeReminders().api(), self.db)}
        self.assertEqual((res["0002"], res["0003"], res["0004"]), ("no elegible",) * 3)
        self.nivel((3000, 2000, 1000), DIEZ.timestamp() + 1)  # 6000 kg: 54 dias
        self.assertEqual(self.r0001(prevision.verificar(DIEZ, FakeReminders().api(), self.db))["estado"], "ok")
        with mock.patch.dict(os.environ, {"PREVISION_OFF": "1"}):
            self.assertEqual(prevision.verificar(DIEZ, FakeReminders().api(), self.db), [])

    def test_coletor_resiliente(self):
        d = load_snapshot()
        data = (d["farms"], {g: (d["lots"][g], d["silos"][g], d["program"][g]["rows"]) for g in d["lots"]},
                d["piensos"], [])
        db = os.path.join(tempfile.mkdtemp(), "c.db")
        with mock.patch.object(collector, "DB", db), mock.patch.object(collector, "snapshot", return_value=data), \
                mock.patch.object(collector, "store_weather"), \
                mock.patch.object(prevision, "verificar", side_effect=RuntimeError("boom")) as verificar:
            collector.run_once()
        verificar.assert_called_once()
        with sqlite3.connect(db) as con:
            self.assertEqual(con.execute("SELECT ok, error FROM collector_runs").fetchall(), [(1, None)])
        con.close()


if __name__ == "__main__":
    unittest.main()
