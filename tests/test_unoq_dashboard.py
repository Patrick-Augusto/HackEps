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
    """Panel 'Silos' (SDD_PREVISION §9): the only write in the dashboard, gated by HACKEPS_DASH_TOKEN."""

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
        env = mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": "s3cret"})
        env.start()
        self.addCleanup(env.stop)

    def puntos(self):
        with sqlite3.connect(serve.DB) as con:
            return con.execute("SELECT granja, silo, kg, origen FROM silo_nivel").fetchall()

    def post(self, **form):
        return self.client.post("/silos/nivel", data=dict({"token": "s3cret", "granja": "0001", "silo": "1"}, **form))

    def login(self, token="s3cret", client=None):
        return (client or self.client).post("/silos/login", data={"token": token})

    def test_post_with_token_writes_point_and_tab_shows_level(self):
        self.login()
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn("sin datos", page)  # no manual point yet
        r = self.post(kg="3000")
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=silos"))
        self.assertEqual(self.puntos(), [("0001", "1", 3000.0, "manual")])
        self.post(silo="2", kg="1500")
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn("3.000 kg", page)
        self.assertIn("1.500 kg", page)
        self.assertIn("no elegible: madres", page)

    def test_token_required(self):
        for form in ({"token": ""}, {"token": "nope"}, {"token": "s3creté"}):
            self.assertEqual(self.post(kg="100", **form).status_code, 403)
        self.assertEqual(self.client.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"}).status_code, 403)
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": ""}):
            self.assertEqual(self.post(kg="100", token="").status_code, 403)
        del os.environ["HACKEPS_DASH_TOKEN"]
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

    def test_cookie_login_and_token_never_in_body_or_location(self):
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn('action="/silos/login"', page)  # read-only: only the login form
        self.assertIn('type="password" name="token"', page)
        self.assertNotIn('action="/silos/nivel"', page)
        self.assertIn('<meta name="referrer" content="no-referrer">', page)
        self.assertNotIn('action="/silos/nivel"', self.client.get("/?tab=silos&token=s3cret").get_data(as_text=True))
        r = self.login()
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=silos"))
        cookie = r.headers["Set-Cookie"]
        for attr in ("dash_token=", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(attr, cookie)
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn('action="/silos/nivel"', page)
        self.assertIn('action="/silos/verificar"', page)
        self.assertNotIn('action="/silos/login"', page)
        responses = [r, self.post(kg="100"), self.client.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"})]
        responses += [self.client.get("/?tab=" + t) for t in ("resumen", "silos", "granjas", "brain", "logs")]
        for resp in responses:
            self.assertNotIn("s3cret", resp.get_data(as_text=True))
            self.assertNotIn("s3cret", resp.headers.get("Location", ""))
        self.assertEqual(len(self.puntos()), 2)  # cookie alone authenticates the second POST

    def test_wrong_login_and_cookieless_or_cross_origin_posts_are_403(self):
        for token in ("", "nope", "s3creté"):
            r = self.login(token)
            self.assertEqual(r.status_code, 403, token)
            self.assertNotIn("Set-Cookie", r.headers)
        anon = dashboard.dash.test_client()
        self.assertEqual(anon.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"}).status_code, 403)
        self.assertEqual(anon.post("/silos/nivel?token=s3cret", data={"granja": "0001", "silo": "1", "kg": "1"}).status_code, 403)
        with mock.patch("prevision.verificar") as verificar:
            self.assertEqual(anon.post("/silos/verificar").status_code, 403)
            self.assertEqual(anon.post("/silos/verificar?token=s3cret").status_code, 403)
        verificar.assert_not_called()
        self.login(client=anon)
        evil = {"Origin": "http://evil.example"}
        self.assertEqual(anon.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"}, headers=evil).status_code, 403)
        self.assertEqual(anon.post("/silos/login", data={"token": "s3cret"}, headers=evil).status_code, 403)
        ok = anon.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"}, headers={"Origin": "http://localhost"})
        self.assertEqual(ok.status_code, 303)
        self.assertEqual(len(self.puntos()), 1)
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": ""}):  # unset -> fail closed, even with the old cookie
            self.assertEqual(self.login("").status_code, 403)
            self.assertEqual(anon.post("/silos/nivel", data={"granja": "0001", "silo": "1", "kg": "1"}).status_code, 403)

    def test_logs_tab_never_shows_the_token(self):
        line = '2026-11-29T10:00:00 raton4 python[1]: 10.0.0.7 - - "GET /?tab=silos&token=s3cret HTTP/1.1" 200 -'
        run = mock.Mock(return_value=mock.Mock(stdout=line + "\n"))
        self.login()  # the whole panel is behind the token
        with mock.patch.object(dashboard.subprocess, "run", run):
            for q in ("", "s3cret", "s3c"):
                body = self.client.get("/?tab=logs&q=" + q).get_data(as_text=True)
                self.assertNotIn("s3cret", body.replace('value="s3cret"', ""), q)  # the echoed filter box aside
            body = self.client.get("/?tab=logs").get_data(as_text=True)
        self.assertIn("token=[token]", body)
        with mock.patch.object(dashboard.subprocess, "run", side_effect=OSError("/secret/path")):
            body = self.client.get("/?tab=logs").get_data(as_text=True)
        self.assertIn("journalctl falló", body)
        self.assertNotIn("/secret/path", body)
        self.assertEqual(dashboard.logging.getLogger("werkzeug").level, dashboard.logging.WARNING)

    def test_tab_renders_with_empty_db(self):
        self.login()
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
                  mock.patch.dict(dashboard.ULTIMA, clear=True), mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": "s3cret"})):
            p.start()
            self.addCleanup(p.stop)
        self.client, self.ahora = dashboard.dash.test_client(), DIEZ

    def click(self, **form):
        return self.client.post("/silos/verificar", data=dict({"token": "s3cret"}, **form))

    def test_click_sends_one_reminder_per_day_and_lists_render(self):
        r = self.click()
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=silos"))
        (c,) = self.brain.creados
        self.assertEqual(c["metadata"]["tipo"], "prevision")
        self.click()
        self.assertEqual(len(self.brain.creados), 1)  # I7: second click the same day sends nothing
        self.client.post("/silos/login", data={"token": "s3cret"})
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn("Última verificación", page)
        self.assertIn("ya avisada hoy", page)  # the last click's result
        self.assertIn("5.000", page)   # pre-order kilos
        self.assertIn("CC-21", page)   # pre-order pienso
        self.assertIn("pendiente", page)
        self.assertIn("2026-11-29", page)  # alert row
        self.assertIn("r1", page)
        self.assertIn('action="/silos/verificar"', page)
        self.assertNotIn('action="/silos/verificar"', dashboard.dash.test_client().get("/?tab=silos").get_data(as_text=True))

    def test_panel_shows_en_camino_like_verificar_and_no_raw_error(self):
        from tests.test_prevision import FakeReminders
        with sqlite3.connect(self.db) as con:  # accepted pre-order arriving tomorrow: I9
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, fecha_entrega, estado) "
                        "VALUES (1, '0001', '[]', 5000, '20261130', 'aceptada')")
        con.close()
        with mock.patch.object(dashboard, "brain_api", FakeReminders("error").api):
            self.click()
        (r,) = [x for x in dashboard.ULTIMA["res"] if x["granja"] == "0001"]
        (g,) = [x for x in dashboard.silos_view(self.ahora) if x["granja"] == "0001"]
        self.assertEqual((g["estado"], g["motivo"]), (r["estado"], r["motivo"]))
        self.assertEqual(g["estado"], "en camino")
        self.client.post("/silos/login", data={"token": "s3cret"})
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn("hay un pedido en camino", page)
        self.q_delete_aceptada()
        with mock.patch.object(dashboard, "brain_api", FakeReminders("error").api), self.assertLogs("prevision") as logs:
            self.click()
        self.assertIn("FakeHTTPError", "\n".join(logs.output))  # the detail stays in the log
        page = self.client.get("/?tab=silos").get_data(as_text=True)
        self.assertIn("Brain falló", page)
        self.assertNotIn("FakeHTTPError", page)

    def q_delete_aceptada(self):
        with sqlite3.connect(self.db) as con:
            con.execute("DELETE FROM preorden WHERE estado = 'aceptada'")
        con.close()

    def test_token_required_and_job_not_run(self):
        with mock.patch("prevision.verificar") as verificar:
            for form in ({"token": ""}, {"token": "nope"}):
                self.assertEqual(self.click(**form).status_code, 403)
            with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": ""}):
                self.assertEqual(self.click(token="").status_code, 403)
            del os.environ["HACKEPS_DASH_TOKEN"]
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


class AlertaPruebaTest(unittest.TestCase):
    """§9 demo button: "Enviar alerta de prueba" overrides I7 and the 08-21 window for one farm, never I9."""
    setUp = VerificarAhoraTest.setUp

    def press(self, granja="0001", **extra):
        return self.client.post("/silos/prueba", data=dict({"token": "s3cret", "granja": granja}, **extra))

    def page(self):
        self.client.post("/silos/login", data={"token": "s3cret"})
        return self.client.get("/?tab=silos").get_data(as_text=True)

    def test_press_writes_one_day_of_feed_and_sends_the_boot_reminder(self):
        import prevision
        self.assertIn('action="/silos/prueba"', self.page())
        r = self.press()
        self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=silos"))
        (c,) = self.brain.creados
        self.assertIn(prevision.MARCA_BOOT, c["text"])
        self.assertEqual(c["metadata"]["tipo"], "prevision")
        g = next(f for f in insights_granjas(self.db) if f["granja"] == "0001")
        puntos = prevision.ultimos_puntos("0001", self.db)
        self.assertTrue(all(p["ts"] == self.ahora.timestamp() and p["kg"] <= p["capacidad"] for p in puntos))
        self.assertAlmostEqual(sum(p["kg"] for p in puntos), g["info"]["kg_dia"])
        pend = dashboard.rows("SELECT id FROM preorden WHERE granja = '0001' AND estado = 'pendiente'")
        self.assertEqual(len(pend), 1)
        page = self.page()
        self.assertIn("Alerta enviada a", page)
        self.assertIn("CC-21", page)
        self.assertIn("Mira el reloj.", page)
        # second press the same day: a second reminder (I7 override), same pending pre-order
        self.press()
        self.assertEqual(len(self.brain.creados), 2)
        self.assertEqual(self.brain.creados[1]["metadata"]["preorden"], pend[0]["id"])
        self.assertEqual(dashboard.rows("SELECT id FROM preorden WHERE granja = '0001' AND estado = 'pendiente'"), pend)

    def test_order_in_transit_blocks_and_shows_why(self):
        with sqlite3.connect(self.db) as con:
            con.execute("INSERT INTO preorden (ts, granja, lineas, kilos, fecha_entrega, estado) "
                        "VALUES (1, '0001', '[]', 5000, '20261130', 'aceptada')")
        con.close()
        self.assertEqual(self.press().status_code, 303)
        self.assertEqual(self.brain.creados, [])
        page = self.page()
        self.assertIn("Alerta no enviada a", page)
        self.assertIn("hay un pedido en camino", page)

    def test_outside_the_window_still_sends(self):
        from datetime import datetime
        with mock.patch.object(dashboard, "now", lambda: datetime(2026, 11, 29, 22, 30)):
            self.press()
        self.assertEqual(len(self.brain.creados), 1)

    def test_lan_peer_without_token_is_403_and_bad_farm_is_400_without_echo(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_HOST": "0.0.0.0"}):
            os.environ.pop("HACKEPS_DASH_TOKEN", None)
            r = dashboard.dash.test_client().post("/silos/prueba", data={"granja": "0001"},
                                                  environ_base={"REMOTE_ADDR": "10.86.210.50"})
        self.assertEqual(r.status_code, 403)
        os.environ["HACKEPS_DASH_TOKEN"] = "s3cret"
        self.assertEqual(self.press(token="nope").status_code, 403)
        r = self.press(granja="<script>9999")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("<script>", r.get_data(as_text=True))
        self.assertEqual(self.brain.creados, [])


def insights_granjas(db):
    import insights
    return insights.granjas(db)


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
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": ""}):
            self.assertEqual(dashboard.dash.test_client().get("/?tab=granjas").status_code, 200)  # nor the panel


if __name__ == "__main__":
    unittest.main()
