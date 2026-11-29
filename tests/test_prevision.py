"""Prevision de pienso (docs/SDD_PREVISION.md §10). P0: I/O de pre-ordenes; P1: motor de estoque; P2-P3 esperan."""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime

import insights
import prevision
from tests.fakes import fake_pp_api, load_snapshot
from tools.unoq.collector import SCHEMA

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
        self.assertEqual(api["marcadas"], [(7, "descartada", None)])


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
            con.execute("CREATE TABLE turns (ts REAL, reply TEXT, state_json TEXT)")
            con.executemany("INSERT INTO turns VALUES (?,?,?)", [
                (1, "Creados: 58. Faltan 1 pedidos. ¿Lo intento otra vez?", estado([58], [pedido, otro])),
                (2, "Pedidos 58, 59 creados", estado([58, 59], [pedido, otro])),
                (3, "Pedido 58 creado", estado([58], [pedido]))])  # anuncio repetido: mismo id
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


class PrevisionPendienteTest(unittest.TestCase):
    @unittest.skip("P2")
    def test_preorden(self):
        """5000 kg de CC-21 en el silo 1 (§6); etapa sin espacio -> None con motivo; multi-lote/madres no elegibles"""

    @unittest.skip("P3")
    def test_verificar_idempotente(self):
        """dos llamadas el mismo dia -> 1 recordatorio (I7); Brain falla -> reserva borrada, misma pre-orden; timeout"""

    @unittest.skip("P3")
    def test_em_transito(self):
        """pedido del reloj o pre-orden aceptada con entrega futura -> verificar no alerta (I9).
        La parte de datos (entregas_reloj, dedupe, en_camino) ya esta en MotorTest."""

    @unittest.skip("P3")
    def test_janela(self):
        """00:30 -> no alerta; 10:00 -> alerta"""

    @unittest.skip("P3")
    def test_coletor_resiliente(self):
        """excepcion en verificar -> collector_runs ok=1 se mantiene"""


if __name__ == "__main__":
    unittest.main()
