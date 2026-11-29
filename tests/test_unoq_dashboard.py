import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

os.environ["HACKEPS_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")

from tools.unoq import dashboard, serve  # noqa: E402  (serve creates the turns table)


def add_turn(ts, agent, estado, reply, delete=0, state=None):
    with sqlite3.connect(serve.DB) as con:
        con.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ts, agent, "u", estado, estado, reply, 200, 100, 80, None, delete, json.dumps(state or {})))


class DashboardHistoryTest(unittest.TestCase):
    def test_conversations_split_and_orders_extracted(self):
        creados = {"ModelParms": {"Creados": [{"pedido_id": 30, "kilos_totales": 27000},
                                              {"pedido_id": 31, "kilos_totales": 1000}],
                                  "Pedido": [{"Granja": "0001"}]}}
        add_turn(1000, "PedidoPienso", "PP_CAPTURE", "¿Para qué granja?")
        add_turn(1010, "PedidoPienso", "PP_CREATE", "Pedidos 30, 31 creados", delete=1, state=creados)
        add_turn(1020, "PedidoPienso", "PP_CAPTURE", "nuevo")        # after delete_conversation
        add_turn(1030, "Recordatorios", "REM_CAPTURE", "hora?")      # agent switch
        add_turn(5000, "Recordatorios", "REM_CAPTURE", "otra vez")   # long gap

        convs = dashboard.conversations()
        self.assertEqual([len(c["turns"]) for c in convs], [1, 1, 1, 2])  # newest first
        self.assertEqual(convs[-1]["outcome"], "PP_CREATE")

        orders = dashboard.orders()
        self.assertEqual(len(orders), 1)
        self.assertEqual((orders[0]["ids"], orders[0]["kilos"], orders[0]["granja"]), ("30, 31", 28000, "0001"))

        client = dashboard.dash.test_client()
        for tab in ("resumen", "conversaciones", "pedidos", "granjas", "brain"):
            self.assertEqual(client.get("/?tab=" + tab).status_code, 200, tab)


class GranjeroBITest(unittest.TestCase):
    """Farmer BI on the public URL: the API crosses the collector's tables, never exposes turns or logs."""

    def test_api_crosses_lot_program_silos(self):
        with sqlite3.connect(serve.DB) as con:
            from tools.unoq import collector
            con.executescript(collector.SCHEMA)
            con.execute("INSERT INTO farms VALUES ('0001','Los Almendros','LLEIDA','ENGORDE',1)")
            con.execute("INSERT INTO lots VALUES ('0001','03',1420,1,'2026-07-20T00:00:00')")
            con.execute("INSERT INTO silos VALUES ('0001','1',10000)")
            con.executemany("INSERT INTO program VALUES (?,?,?,?,?,?,?,?,?)", [
                ("0001", "1", None, "CL-02", "Starter", 5000, 5250, 10, 10),
                ("0001", "2", None, "CC-21", "Prestarter", 12000, 9100, 10, 10)])
        client = serve.app.app.test_client()
        self.assertEqual(client.get("/").status_code, 302)
        self.assertEqual(client.get("/granja").status_code, 302)  # the app needs the trailing slash
        bi = client.get("/granja/api/bi").get_json()
        g = bi["granjas"][0]
        self.assertEqual((g["granja"], g["animales"], g["etapa"], g["pienso"], g["pendiente"]), ("0001", 1420, 2, "CC-21", 2900))
        self.assertEqual((g["cabe"], g["puede_pedir"]), (4100, False))  # max 13200 - real 9100 = 4100 < 5000
        self.assertEqual([(e["etapa"], e["min"], e["max"]) for e in bi["programa"]], [(1, 4500, 5500), (2, 10800, 13200)])
        self.assertEqual(bi["silos"], [{"granja": "0001", "silo": "1", "capacidad": 10000, "piensos": []}])
        add_turn(2000, "PedidoPienso", "PP_CREATE", "Pedido 77 creado: 5000 kg para la granja 0001.", delete=1,
                 state={"ModelParms": {"Creados": [{"pedido_id": 77, "kilos_totales": 5000}],
                                       "Pedido": [{"Granja": "0001", "Lineas": [{"Pienso": "CC-21"}]}]}})
        body = client.get("/granja/api/bi").get_json()
        self.assertEqual(set(body["pedidos"][0]), {"ts", "fecha", "granja", "ids", "kilos", "piensos"})
        raw = client.get("/granja/api/bi").get_data(as_text=True)
        self.assertNotIn("creado: 5000 kg", raw)  # the agent's reply text never reaches the public URL
        self.assertNotIn("user_text", raw)

    def test_prevision_closed_fields_and_14_day_series(self):
        from datetime import datetime
        from tools.unoq import collector, granjero
        ahora = datetime(2026, 11, 29, 10, 0)
        with sqlite3.connect(serve.DB) as con:
            con.executescript(collector.SCHEMA)
            for t in ("farms", "lots", "silos", "program", "piensos", "silo_nivel", "turns"):
                con.execute("DELETE FROM " + t)
            con.executemany("INSERT INTO farms VALUES (?,?,?,?,?)", [
                ("0001", "Los Almendros", "LLEIDA", "ENGORDE", 1), ("0002", "La Pared", "LLEIDA", "MADRES", 1),
                ("0003", "El Pino", "LLEIDA", "ENGORDE", 1)])
            con.executemany("INSERT INTO lots VALUES (?,?,?,?,?)", [("0001", "03", 1420, 1, "2026-07-20T00:00:00"),
                                                                   ("0003", "01", 900, 1, "2026-07-20T00:00:00")])
            con.executemany("INSERT INTO silos VALUES (?,?,?)", [("0001", "1", 12000), ("0001", "2", 9000),
                                                                ("0003", "1", 10000)])
            con.executemany("INSERT INTO program VALUES (?,?,?,?,?,?,?,?,?)", [
                ("0001", "2", None, "CC-21", "Prestarter", 30000, 14550, 10, 10),
                ("0003", "2", None, "CC-21", "Prestarter", 30000, 9000, 10, 10)])
            con.execute("INSERT INTO piensos VALUES ('CC-21','Prestarter',2,0,1)")
            con.executemany("INSERT INTO silo_nivel VALUES (?,?,?,?,?)",
                            [(ahora.timestamp(), "0001", "1", 150, "manual"), (ahora.timestamp(), "0001", "2", 50, "manual")])
        p = {g["granja"]: g["prevision"] for g in granjero.bi(ahora=ahora)["granjas"]}
        for v in p.values():
            self.assertEqual(set(v), set(granjero.PREVISION))  # I8: closed list, same keys in every state
        self.assertEqual(p["0002"]["motivo"], "no elegible: madres")
        self.assertEqual((p["0003"]["motivo"], p["0003"]["serie_14d"]), ("sin datos", None))
        a = p["0001"]
        self.assertIsNone(a["motivo"])
        self.assertEqual((a["estoque"], a["plazo"], a["alerta"]), (200, 1, True))  # 200 kg / ~111 kg/dia <= 1 + 1
        self.assertEqual(len(a["serie_14d"]), 14)
        self.assertEqual(set(a["serie_14d"][0]), {"fecha", "kg"})
        self.assertEqual(a["serie_14d"][0], {"fecha": "2026-11-29", "kg": 200.0})
        self.assertEqual(a["preorden"], {"kilos": 5000, "pienso": "CC-21"})
        add_turn(3000, "PedidoPienso", "PP_CONFIRM", "Tengo preparado un pedido secreto para Los Almendros")
        raw = serve.app.app.test_client().get("/granja/api/bi").get_data(as_text=True)
        self.assertIn('"prevision"', raw)
        self.assertNotIn("pedido secreto", raw)  # the public URL never carries conversation text


class SilosTest(unittest.TestCase):
    """Panel 'Silos' (SDD_PREVISION §9): the only write in the dashboard, gated by DASH_TOKEN."""

    def setUp(self):
        from tools.unoq import collector
        with sqlite3.connect(serve.DB) as con:
            con.executescript(collector.SCHEMA)
            for t in ("farms", "lots", "silos", "program", "silo_nivel"):
                con.execute("DELETE FROM " + t)
            con.executemany("INSERT INTO farms VALUES (?,?,?,?,?)", [
                ("0001", "Los Almendros", "LLEIDA", "ENGORDE", 1), ("0002", "La Pared", "LLEIDA", "MADRES", 1)])
            con.execute("INSERT INTO lots VALUES ('0001','03',1420,1,'2026-07-20T00:00:00')")
            con.executemany("INSERT INTO silos VALUES (?,?,?)", [("0001", "1", 10000), ("0001", "2", 9000)])
            con.execute("INSERT INTO program VALUES ('0001','1',NULL,'CC-21','x',12000,9100,10,10)")
        self.client = dashboard.dash.test_client()
        env = mock.patch.dict(os.environ, {"DASH_TOKEN": "s3cret"})
        env.start()
        self.addCleanup(env.stop)

    def puntos(self):
        with sqlite3.connect(serve.DB) as con:
            return con.execute("SELECT granja, silo, kg, origen FROM silo_nivel").fetchall()

    def post(self, **form):
        return self.client.post("/silos/nivel", data=dict({"token": "s3cret", "granja": "0001", "silo": "1"}, **form))

    def test_post_with_token_writes_point_and_tab_shows_level(self):
        page = self.client.get("/?tab=silos&token=s3cret").get_data(as_text=True)
        self.assertIn("sin datos", page)  # no manual point yet
        r = self.post(kg="3000")
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=silos&token=s3cret"))
        self.assertEqual(self.puntos(), [("0001", "1", 3000.0, "manual")])
        self.post(silo="2", kg="1500")
        page = self.client.get("/?tab=silos&token=s3cret").get_data(as_text=True)
        self.assertIn("3.000 kg", page)
        self.assertIn("1.500 kg", page)
        self.assertIn("no elegible: madres", page)

    def test_token_required(self):
        for form in ({"token": ""}, {"token": "nope"}, {"token": "s3creté"}):
            self.assertEqual(self.post(kg="100", **form).status_code, 403)
        self.assertEqual(self.client.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"}).status_code, 403)
        with mock.patch.dict(os.environ, {"DASH_TOKEN": ""}):
            self.assertEqual(self.post(kg="100", token="").status_code, 403)
        del os.environ["DASH_TOKEN"]
        self.assertEqual(self.post(kg="100").status_code, 403)  # unset -> fail closed
        self.assertEqual(self.puntos(), [])

    def test_invalid_kg_or_silo_rejected_without_echo(self):
        for form in ({"kg": "<b>mucho</b>"}, {"kg": "-1"}, {"kg": "10001"}, {"kg": "nan"}, {"kg": "inf"}, {"kg": ""},
                     {"kg": "100", "silo": "<i>9</i>"}, {"kg": "100", "granja": "0002"}):
            r = self.post(**form)
            self.assertEqual(r.status_code, 400, form)
            body = r.get_data(as_text=True)
            self.assertFalse(any(v in body for v in form.values() if len(v) > 2), form)
        self.assertEqual(self.puntos(), [])

    def test_token_only_rendered_to_token_holders(self):
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertNotIn("s3cret", page)
        self.assertNotIn("<form method=\"post\"", page)
        self.assertIn('name="token" value="s3cret"', self.client.get("/?tab=silos&token=s3cret").get_data(as_text=True))
        self.assertNotIn("s3cret", self.client.get("/?tab=silos&token=wrong").get_data(as_text=True))

    def test_tab_renders_with_empty_db(self):
        with mock.patch.object(dashboard, "DB", os.path.join(tempfile.mkdtemp(), "vacia.db")):
            r = self.client.get("/?tab=silos")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Sin snapshot de Brain", r.get_data(as_text=True))


class VerificarAhoraTest(unittest.TestCase):
    """P5b: "Verificar ahora" runs prevision.verificar (fake Brain, 10:00 clock); lists of pre-orders and alerts."""

    def setUp(self):
        from tests.test_prevision import DIEZ, FakeReminders, snapshot_db
        from tools.unoq import granjero
        self.db, self.brain = snapshot_db(), FakeReminders()
        with sqlite3.connect(self.db) as con:  # 200 kg in 0001 -> 1,8 days <= plazo 1 + 1: alerta
            con.executemany("INSERT INTO silo_nivel VALUES (?,?,?,?,'manual')",
                            [(DIEZ.timestamp(), "0001", s, kg) for s, kg in zip("123", (100, 50, 50))])
        con.close()
        for p in (mock.patch.object(dashboard, "DB", self.db), mock.patch.object(granjero, "DB", self.db),
                  mock.patch.object(dashboard, "now", lambda: DIEZ),
                  mock.patch.object(dashboard, "brain_api", self.brain.api),
                  mock.patch.dict(dashboard.ULTIMA, clear=True), mock.patch.dict(os.environ, {"DASH_TOKEN": "s3cret"})):
            p.start()
            self.addCleanup(p.stop)
        self.client, self.ahora = dashboard.dash.test_client(), DIEZ

    def click(self, **form):
        return self.client.post("/silos/verificar", data=dict({"token": "s3cret"}, **form))

    def test_click_sends_one_reminder_per_day_and_lists_render(self):
        r = self.click()
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=silos&token=s3cret"))
        (c,) = self.brain.creados
        self.assertEqual(c["metadata"]["tipo"], "prevision")
        self.click()
        self.assertEqual(len(self.brain.creados), 1)  # I7: second click the same day sends nothing
        page = self.client.get("/?tab=silos&token=s3cret").get_data(as_text=True)
        self.assertIn("Última verificación", page)
        self.assertIn("ya avisada hoy", page)  # the last click's result
        self.assertIn("5.000", page)   # pre-order kilos
        self.assertIn("CC-21", page)   # pre-order pienso
        self.assertIn("pendiente", page)
        self.assertIn("2026-11-29", page)  # alert row
        self.assertIn("r1", page)
        self.assertIn('action="/silos/verificar"', page)
        self.assertNotIn('action="/silos/verificar"', self.client.get("/?tab=silos").get_data(as_text=True))

    def test_token_required_and_job_not_run(self):
        with mock.patch("prevision.verificar") as verificar:
            for form in ({"token": ""}, {"token": "nope"}):
                self.assertEqual(self.click(**form).status_code, 403)
            with mock.patch.dict(os.environ, {"DASH_TOKEN": ""}):
                self.assertEqual(self.click(token="").status_code, 403)
            del os.environ["DASH_TOKEN"]
            self.assertEqual(self.click().status_code, 403)  # unset -> fail closed
        verificar.assert_not_called()
        self.assertEqual(self.brain.creados, [])

    def test_bi_shows_the_stored_pending_preorder(self):
        from tools.unoq import granjero
        lineas = [{"Pienso": "XX-99", "LineasPienso": [{"Kilos": "6100", "Silo": "2"}]}]
        with sqlite3.connect(self.db) as con:
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, estado) VALUES (1, '0001', ?, 6100, "
                        "'pendiente')", (json.dumps(lineas),))
        con.close()
        p = next(g for g in granjero.bi(ahora=self.ahora)["granjas"] if g["granja"] == "0001")["prevision"]
        self.assertEqual(p["preorden"], {"kilos": 6100, "pienso": "XX-99"})  # what the watch offers, not recomputed
        self.assertEqual(set(p), set(granjero.PREVISION))

    def test_granjero_does_not_import_dashboard(self):
        from tools.unoq import granjero
        with open(granjero.__file__, encoding="utf-8") as fh:
            imports = [l for l in fh if l.startswith(("import ", "from "))]
        self.assertFalse([l for l in imports if "dashboard" in l], imports)
        self.assertFalse(hasattr(dashboard, "motivo_no_elegible"))


class GranjeroNullWeatherTest(unittest.TestCase):
    def test_null_tmax_does_not_break_the_bi(self):
        from tools.unoq import granjero
        with sqlite3.connect(serve.DB) as con:
            from tools.unoq import collector
            con.executescript(collector.SCHEMA)
            con.execute("INSERT OR REPLACE INTO farms VALUES ('0099','Prueba','LLEIDA','ENGORDE',1)")
            con.execute("DELETE FROM aux_clima")
            con.execute("INSERT INTO aux_clima VALUES ('LLEIDA', date('now'), NULL, NULL, 0)")
        r = serve.app.app.test_client().get("/granja/api/bi")
        self.assertEqual(r.status_code, 200)
        g = [x for x in r.get_json()["granjas"] if x["granja"] == "0099"][0]
        self.assertIsNone(g["tmax"])


if __name__ == "__main__":
    unittest.main()
