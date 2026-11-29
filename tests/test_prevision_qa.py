"""Regresiones del QA de la prevision (docs/SDD_PREVISION.md §12): pedido doble, capacidad 0, "espera", dias."""
import copy
import json
import sqlite3
import unittest
from unittest import mock

import requests

import insights
import prevision
from PedidoPienso.pp_rules import dias_txt
from tests.fakes import fake_pp_api
from tests.test_pedido_pienso import PREORDEN, VALIDO, llm, pedido, turn
from tests.test_prevision import DIEZ, FakeReminders, snapshot_db
from tools.unoq import granjero


def _sql(db, sql, args=()):
    with sqlite3.connect(db) as con:
        rows = con.execute(sql, args).fetchall()
    con.close()
    return rows


def _nivel(db, kgs, silos="123"):
    with sqlite3.connect(db) as con:
        con.executemany("INSERT INTO silo_nivel VALUES (?,?,?,?,'manual')",
                        [(DIEZ.timestamp(), "0001", s, kg) for s, kg in zip(silos, kgs)])
    con.close()


def _pedido_reloj(db, kilos, silo, fecha):
    estado = {"ModelParms": {"Creados": [{"pedido_id": 77, "kilos_totales": kilos}], "Pedido": [
        {"Granja": "0001", "FechaPedido": fecha, "Lineas": [{"Pienso": "CC-21", "LineasPienso": [
            {"Kilos": str(kilos), "Silo": silo}]}]}]}}
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE IF NOT EXISTS turns (ts REAL, reply TEXT, state_json TEXT, delete_conversation INTEGER)")
        con.execute("INSERT INTO turns VALUES (1, 'Pedido 77 creado', ?, 1)", (json.dumps(estado),))
    con.close()


class PedidoDobleTest(unittest.TestCase):
    def test_own_order_accepts_the_farms_pending_preorder(self):
        api = fake_pp_api(preorden=PREORDEN)
        out, _ = turn("granja 1, seis mil de crecimiento 31 en el silo 1 y cuatro mil en el 2", llm("PP_CAPTURE", VALIDO),
                      api=api)
        self.assertNotIn("PreordenId", out["agent_state"]["ModelParms"])  # sus lineas mandan: no se ofrece
        turn("sí", llm("PP_CREATE", VALIDO), prev=out["agent_state"], api=api)
        self.assertEqual(len(api["created"]), 1)
        self.assertEqual(api["marcadas"], [(7, "aceptada", 1000, "0001")])
        out, _ = turn("quiero hacer un pedido", llm("PP_WAITING_REQUEST"), api=api)
        self.assertNotIn("Tengo preparado", out["reply"])  # ya no se ofrece otra vez

    def test_own_order_of_another_farm_leaves_it_pending(self):
        api = fake_pp_api(preorden=dict(PREORDEN, granja="0009"))
        out, _ = turn("granja 1, seis mil de crecimiento 31 en el silo 1 y cuatro mil en el 2", llm("PP_CAPTURE", VALIDO),
                      api=api)
        turn("sí", llm("PP_CREATE", VALIDO), prev=out["agent_state"], api=api)
        self.assertEqual(api["marcadas"], [])

    def test_no_pending_offered_when_farm_has_an_order_on_its_way(self):
        db = snapshot_db()
        with sqlite3.connect(db) as con:
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, dias_hasta_vacio, estado) "
                        "VALUES (1, '0001', ?, 5000, 1.8, 'pendiente')", (json.dumps(PREORDEN["lineas"]),))
        con.close()
        self.assertEqual(prevision.preorden_pendiente(db, ahora=DIEZ)["granja"], "0001")
        _pedido_reloj(db, 6000, "1", "20261130")  # pedido propio aun por llegar (I9)
        self.assertIsNone(prevision.preorden_pendiente(db, ahora=DIEZ))
        self.assertIsNone(prevision.preorden_pendiente(db, "0001", ahora=DIEZ))
        _sql(db, "DELETE FROM turns")
        _sql(db, "INSERT INTO preorden (ts, granja, lineas, kilos, fecha_entrega, estado) "
                 "VALUES (2, '0001', '[]', 5000, '20261130', 'aceptada')")
        self.assertIsNone(prevision.preorden_pendiente(db, ahora=DIEZ))


class EsperaTest(unittest.TestCase):
    def test_espera_keeps_the_preorder_and_asks_again(self):
        api = fake_pp_api(preorden=PREORDEN)
        out, _ = turn("quiero hacer un pedido", llm("PP_WAITING_REQUEST"), api=api)
        out, _ = turn("espera", llm("PP_CONFIRM", out["agent_state"]["ModelParms"]["Pedido"]), prev=out["agent_state"],
                      api=api)
        parms = out["agent_state"]["ModelParms"]
        self.assertEqual((parms["Estado"], parms["PreordenId"]), ("PP_CONFIRM", 7))
        self.assertIn("Di sí o no", out["reply"])
        self.assertEqual(api["marcadas"], [])
        turn("sí", llm("PP_CREATE", VALIDO), prev=out["agent_state"], api=api)
        self.assertEqual(api["marcadas"], [(7, "aceptada", 1000, "0001")])
        for no in ("no", "no gracias"):
            api = fake_pp_api(preorden=PREORDEN)
            out, _ = turn("quiero hacer un pedido", llm("PP_WAITING_REQUEST"), api=api)
            turn(no, llm("PP_CONFIRM"), prev=out["agent_state"], api=api)
            self.assertEqual(api["marcadas"], [(7, "descartada", None, "0001")], no)


class GranjaNombradaTest(unittest.TestCase):
    def test_named_farm_gets_its_own_preorder(self):
        api = fake_pp_api(preorden=PREORDEN)
        out, _ = turn("pedido para la granja 1", llm("PP_CAPTURE", pedido("0001")), api=api)
        self.assertEqual(out["agent_state"]["ModelParms"]["PreordenId"], 7)
        self.assertIn(("preorden_pendiente", (), {"granja": "0001"}), api["calls"])


class DiasTest(unittest.TestCase):
    def test_reminder_and_agent_say_the_same_days(self):
        self.assertEqual([dias_txt(d) for d in (0.2, 1.8, 2.0, 2.9)], ["1 día", "1 día", "2 días", "2 días"])
        self.assertIn("en 1 día.", prevision._texto("Los Almendros", 1.8, []))
        out, _ = turn("quiero hacer un pedido", llm("PP_WAITING_REQUEST"), api=fake_pp_api(preorden=PREORDEN))
        self.assertIn("sin pienso en 1 día.", out["reply"])  # dias_hasta_vacio 1,8


class CapacidadTest(unittest.TestCase):
    def test_all_silos_capacity_zero_never_divides_by_zero(self):
        db = snapshot_db()
        _sql(db, "UPDATE silos SET capacidad = 0 WHERE granja = '0001'")
        _nivel(db, (0, 0, 0))
        r = next(x for x in prevision.verificar(DIEZ, FakeReminders().api(), db) if x["granja"] == "0001")
        self.assertEqual((r["estado"], r["motivo"]), ("sin datos", "sin capacidad"))
        pre = prevision.preorden_motivo("0001", {"1": 0, "2": 0, "3": 0}, 100, prevision.brain_snapshot(db), DIEZ)
        self.assertEqual(pre, (None, "sin capacidad"))

    def test_capacity_zero_silo_excluded_and_stock_capped(self):
        db = snapshot_db()
        _sql(db, "UPDATE silos SET capacidad = 0 WHERE granja = '0001' AND silo = '3'")
        _nivel(db, (100, 100), silos="12")  # el silo 3 no tiene nivel: no deja la granja "sin datos"
        self.assertEqual([p["silo"] for p in prevision.ultimos_puntos("0001", db)], ["1", "2"])
        r = next(x for x in prevision.verificar(DIEZ, FakeReminders().api(), db) if x["granja"] == "0001")
        self.assertEqual(r["estado"], "alerta")
        puntos = [{"silo": "1", "capacidad": 1000, "ts": DIEZ.timestamp(), "kg": 900}]
        e = prevision.estoque_hoy(puntos, [{"fecha_entrega": DIEZ.strftime("%Y%m%d"), "silos": {"1": 5000}}], 0, DIEZ)
        self.assertEqual(e, {"1": 900})  # la entrega del mismo dia del punto ya esta contada
        e = prevision.estoque_hoy([dict(puntos[0], ts=puntos[0]["ts"] - 86400)],
                                  [{"fecha_entrega": DIEZ.strftime("%Y%m%d"), "silos": {"1": 5000}}], 0, DIEZ)
        self.assertEqual(e, {"1": 1000})  # nunca mas que la capacidad

    def test_one_bad_farm_never_stops_the_others(self):
        db = snapshot_db()
        _nivel(db, (100, 50, 50))
        real = prevision.consumo_diario

        def roto(g):
            if g["granja"] == "0001":
                raise ZeroDivisionError("datos raros")
            return real(g)
        with mock.patch.object(prevision, "consumo_diario", roto), self.assertLogs("prevision"):
            res = prevision.verificar(DIEZ, FakeReminders().api(), db)
        self.assertEqual(next(x for x in res if x["granja"] == "0001")["estado"], "error")
        self.assertEqual(len(res), len(insights.granjas(db)))  # las demas siguen


class ConnectionErrorTest(unittest.TestCase):
    def test_connection_error_after_sending_is_checked_like_a_timeout(self):
        db = snapshot_db()
        _nivel(db, (100, 50, 50))
        brain = FakeReminders()

        def cae(*args, **kwargs):
            FakeReminders.create_reminder(brain, *args, **kwargs)  # Brain lo crea y la conexion se corta
            raise requests.ConnectionError()
        api = dict(brain.api(), create_reminder=cae)
        r = next(x for x in prevision.verificar(DIEZ, api, db) if x["granja"] == "0001")
        self.assertEqual((r["estado"], r["reminder_id"]), ("alerta", "r1"))
        self.assertEqual(_sql(db, "SELECT reminder_id FROM alerta"), [("r1",)])  # reserva guardada, no se reenvia


class BiTest(unittest.TestCase):
    def setUp(self):
        self.db = snapshot_db()
        _nivel(self.db, (100, 50, 50))
        p = mock.patch.object(granjero, "DB", self.db)
        p.start()
        self.addCleanup(p.stop)

    def g(self, gid="0001"):
        return next(x for x in granjero.bi(ahora=DIEZ)["granjas"] if x["granja"] == gid)

    def test_alerta_false_with_an_order_on_its_way(self):
        self.assertTrue(self.g()["prevision"]["alerta"])
        _sql(self.db, "INSERT INTO preorden (ts, granja, lineas, kilos, fecha_entrega, estado) "
                      "VALUES (1, '0001', '[]', 5000, '20261130', 'aceptada')")
        p = self.g()["prevision"]
        self.assertEqual((p["alerta"], p["preorden"]), (False, None))

    def test_cabe_subtracts_watch_orders_not_delivered(self):
        antes = self.g()["cabe"]
        _pedido_reloj(self.db, 1000, "1", "20261130")
        self.assertEqual(self.g()["cabe"], max(0, antes - 1000))
        self.assertIsNotNone(self.g("0003")["cabe"])  # madres: capacidad de los silos con programa

    def test_turns_read_once_and_one_bad_farm_does_not_break_the_bi(self):
        with mock.patch("insights.pedidos_reloj", wraps=insights.pedidos_reloj) as a, \
                mock.patch("prevision.pedidos_reloj", wraps=prevision.pedidos_reloj) as b:
            granjero.bi(ahora=DIEZ)
        self.assertEqual(a.call_count + b.call_count, 1)
        real = granjero._prevision
        with mock.patch.object(granjero, "_prevision",
                               lambda g, ahora: 1 / 0 if g["granja"] == "0001" else real(g, ahora)), \
                self.assertLogs("tools.unoq.granjero"):
            p = self.g()["prevision"]
        self.assertEqual((p["motivo"], set(p)), ("sin datos", set(granjero.PREVISION)))


if __name__ == "__main__":
    unittest.main()
