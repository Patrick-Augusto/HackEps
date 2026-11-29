import copy
import unittest
from datetime import date, datetime

import insights
from PedidoPienso.PedidoPiensoAgent import PedidoPiensoAgent
from PedidoPienso.pp_matching import resolve
from PedidoPienso.pp_rules import KILOS_MAX_PEDIDO, KILOS_MIN_PEDIDO, fecha_entrega, parse_kilos, validate_pedido
from tests.fakes import FakeHTTPError, fake_pp_api, load_snapshot

AHORA = datetime(2026, 11, 30, 10, 0)  # lunes, antes del corte


def pedido(granja, *lineas, lote=""):
    """lineas: (pienso, [(kilos, silo), ...])"""
    return [{
        "Granja": granja, "FechaPedido": "", "LoteGranja": lote, "Observaciones": "",
        "Lineas": [{"Pienso": p, "LineasPienso": [{"Kilos": str(k), "Silo": str(s)} for k, s in partes]}
                   for p, partes in lineas],
    }]


def check(pedidos, api=None):
    return validate_pedido(pedidos, api or fake_pp_api(), ahora=AHORA)


def con_silos(sugerencia, silo):
    """La propuesta (sin silo) con el silo que dice el usuario."""
    return [{"Pienso": l["Pienso"], "LineasPienso": [dict(lp, Silo=silo) for lp in l["LineasPienso"]]}
            for l in copy.deepcopy(sugerencia)]


def code(res):
    return res["problem"]["code"] if res["problem"] else "OK"


class MatchingTest(unittest.TestCase):
    def setUp(self):
        snap = load_snapshot()
        self.farms = [(f["Granja"], f["Nombre"]) for f in snap["farms"]]
        self.piensos = list({p["Pienso"]: (p["Pienso"], p["Descripcion"]) for p in snap["piensos"]}.values())

    def test_farm(self):
        for texto in ("granja 9", "granja nueve", "los olivos", "olibos", "0009"):
            self.assertEqual(resolve(texto, self.farms)["value"], "0009", texto)
        self.assertEqual(resolve("can", self.farms)["status"], "choice")
        self.assertEqual(resolve("granja 99", self.farms)["status"], "none")
        self.assertEqual(resolve("una granja", self.farms)["status"], "none")

    def test_pienso_y_silo(self):
        for texto in ("crecimiento 31", "pienso treinta y uno", "CC-31", "cc31", "crecimiento engorde"):
            self.assertEqual(resolve(texto, self.piensos)["value"], "CC-31", texto)
        self.assertEqual(resolve("crecimiento", self.piensos)["status"], "choice")
        silos = [("1", ""), ("2", ""), ("3", "")]
        self.assertEqual(resolve("silo dos", silos)["value"], "2")
        self.assertEqual(resolve("silo 7", silos)["status"], "none")

    def test_kilos(self):
        self.assertEqual(parse_kilos("6.000"), 6000)
        self.assertEqual(parse_kilos("6000 kg"), 6000)
        self.assertEqual(parse_kilos("seis mil"), 6000)
        self.assertLess(parse_kilos("-5000"), 0)
        self.assertEqual(parse_kilos("menos mil kilos"), -1000)
        self.assertIsNone(parse_kilos(""))


class RulesTest(unittest.TestCase):
    def test_valid_engorde_two_feeds_two_silos(self):
        # 0001: etapa actual 2 (minimo 9000 alcanzado con 9100) -> se permite etapa 3
        res = check(pedido("los almendros", ("CC-21", [(3000, 1)]), ("crecimiento 31", [(6000, "dos"), (4000, 3)])))
        self.assertEqual(code(res), "OK")
        p = res["pedido"]
        self.assertEqual((p["Granja"], p["LoteGranja"], p["FechaPedido"]), ("0001", "03", "20261201"))
        self.assertEqual(p["Lineas"][1]["Pienso"], "CC-31")
        self.assertEqual(p["Lineas"][1]["LineasPienso"][0], {"Kilos": "6000", "Silo": "2"})

    def test_valid_madres(self):
        self.assertEqual(code(check(pedido("0006", ("CM-20", [(6000, 2)])))), "OK")

    def test_farm_errors(self):
        self.assertEqual(code(check(pedido("la dehesilla", ("CC-31", [(6000, 1)])))), "FARM_NOT_VIGENTE")
        self.assertEqual(code(check(pedido("granja 99"))), "FARM_NOT_FOUND")
        api = fake_pp_api()
        def farm_404(granja):
            raise FakeHTTPError(404)
        api["get_farm"] = farm_404
        self.assertEqual(code(check(pedido("0009"), api)), "FARM_NOT_FOUND")
        dos = pedido("0001", ("CC-31", [(6000, 1)])) + pedido("0009", ("CC-41", [(6000, 1)]))
        self.assertEqual(code(check(dos)), "MULTI_FARM")
        self.assertEqual(code(check(pedido(""))), "MISSING")

    def test_lots(self):
        self.assertEqual(code(check(pedido("0004", ("CC-41", [(6000, 1)])))), "NO_ACTIVE_LOT")
        res = check(pedido("0002", ("CC-31", [(6000, 1)])))
        self.assertEqual((code(res), res["problem"]["campo"]), ("CHOICE", "LoteGranja"))
        self.assertIn("02", res["problem"]["text"])
        self.assertIn("03", res["problem"]["text"])
        res = check(pedido("0002", ("CC-31", [(6000, 1)]), lote="lote tres"))
        self.assertEqual((code(res), res["pedido"]["LoteGranja"]), ("OK", "03"))

    def test_silos_and_capacity(self):
        self.assertEqual(code(check(pedido("0001", ("CC-31", [(6000, 7)])))), "SILO_NOT_FOUND")
        # silo 2 de 0001 admite 9000: 5000 + 5000 en dos lineas distintas lo supera
        res = check(pedido("0001", ("CC-21", [(5000, 2)]), ("CC-31", [(5000, 2)])))
        self.assertEqual(code(res), "SILO_OVER_CAPACITY")

    def test_kilos_and_totals(self):
        self.assertEqual(code(check(pedido("0001", ("CC-31", [(0, 1)])))), "KILOS_INVALID")
        self.assertEqual(code(check(pedido("0001", ("CC-31", [("-500", 1)])))), "KILOS_INVALID")
        self.assertEqual(code(check(pedido("0001", ("CC-31", [(4999, 1)])))), "TOTAL_UNDER_MIN")
        self.assertEqual(code(check(pedido("0001", ("CC-31", [(5000, 1)])))), "OK")
        self.assertEqual(code(check(pedido("0006", ("CM-40", [(15000, 5), (12001, 6)])))), "OK")  # se divide
        self.assertEqual(code(check(pedido("0006", ("CM-40", [(15000, 5), (12000, 6)])))), "OK")
        self.assertEqual(code(check(pedido("0001", ("CC-31", [("", 1)])))), "MISSING")
        self.assertEqual(code(check(pedido("0001", ("CC-31", [(6000, "")])))), "MISSING")

    def test_madres_program(self):
        self.assertEqual(code(check(pedido("0006", ("CM-40", [(6000, 1)])))), "PIENSO_WRONG_SILO")
        self.assertEqual(code(check(pedido("0006", ("CC-31", [(6000, 1)])))), "PIENSO_WRONG_CIRCUIT")
        self.assertEqual(code(check(pedido("0001", ("CM-20", [(6000, 1)])))), "PIENSO_WRONG_CIRCUIT")

    def test_engorde_stage_order(self):
        # 0001 va por la etapa 2: el pienso de la etapa 1 ya no toca
        self.assertEqual(code(check(pedido("0001", ("CL-02", [(6000, 1)])))), "PIENSO_WRONG_STAGE")

    def test_engorde_min_to_pass(self):
        # 0005: etapa 2 Real=4800, minimo 8625 -> faltan 3825 para pasar a la 3
        res = check(pedido("0005", ("CC-31", [(6000, 3)])))
        self.assertEqual(code(res), "STAGE_MIN_NOT_REACHED")
        self.assertIn("3825", res["problem"]["text"])
        self.assertEqual(code(check(pedido("0005", ("CC-21", [(3000, 2)]), ("CC-31", [(6000, 3)])))),
                         "STAGE_MIN_NOT_REACHED")
        # con 4000 de etapa 2 se alcanza el minimo, da igual el orden de las lineas
        self.assertEqual(code(check(pedido("0005", ("CC-21", [(4000, 2)]), ("CC-31", [(6000, 3)])))), "OK")
        self.assertEqual(code(check(pedido("0005", ("CC-31", [(6000, 3)]), ("CC-21", [(4000, 2)])))), "OK")

    def test_engorde_max(self):
        # 0009 = ejemplo de la guia: maximo 35000, Real 33000 -> solo quedan 2000
        res = check(pedido("0009", ("CC-31", [(5000, 1)])))
        self.assertEqual(code(res), "STAGE_MAX_EXCEEDED")
        self.assertIn("2000", res["problem"]["text"])
        self.assertEqual(code(check(pedido("0009", ("CC-31", [(2000, 1)]), ("CC-41", [(6000, 2)])))), "OK")

    def test_medicated_last_stage(self):
        snap = load_snapshot()
        snap["lots"]["0004"][0]["Estado"] = True  # 0004 va por la etapa 4 (ultima)
        res = check(pedido("0004", ("CL-03", [(6000, 1)])), fake_pp_api(snap))
        self.assertEqual(code(res), "MEDICATED_LAST_STAGE")
        self.assertEqual(code(check(pedido("0004", ("CC-41", [(6000, 1)])), fake_pp_api(snap))), "OK")

    def test_secondary_feeds(self):
        # 0002: etapa 3, pendiente 23000-11200 = 11800
        self.assertEqual(code(check(pedido("0002", ("CC-32", [(5000, 1)]), lote="02"))), "OK")
        self.assertEqual(code(check(pedido("0002", ("CC-32", [(10000, 1), (2000, 2)]), lote="02"))),
                         "SECONDARY_OVER_PENDING")
        self.assertEqual(code(check(pedido("0002", ("CC-22", [(5000, 1)]), lote="02"))), "SECONDARY_NOT_ALLOWED")

    def test_brain_error(self):
        res = check(pedido("0001", ("CC-31", [(6000, 1)])), fake_pp_api(fail={"get_farm_silos"}))
        self.assertEqual(code(res), "BRAIN_ERROR")

    def test_fecha_entrega(self):
        f = fecha_entrega
        self.assertEqual(f(datetime(2026, 11, 30, 12, 59)), "20261201")  # lunes antes del corte
        self.assertEqual(f(datetime(2026, 11, 30, 13, 0)), "20261202")
        self.assertEqual(f(datetime(2026, 12, 3, 13, 0)), "20261207")  # jueves tarde -> sabado -> lunes
        self.assertEqual(f(datetime(2026, 12, 4, 12, 0)), "20261207")  # viernes -> lunes
        self.assertEqual(f(datetime(2026, 12, 4, 14, 0)), "20261208")  # viernes tarde -> martes
        self.assertEqual(f(datetime(2026, 12, 6, 13, 0)), "20261208")  # domingo tarde -> martes
        self.assertEqual(f(datetime(2026, 11, 30, 10, 0), "20261210"), "20261210")
        self.assertEqual(f(datetime(2026, 11, 30, 10, 0), "20261212"), "20261214")  # sabado -> lunes
        self.assertEqual(f(datetime(2026, 11, 30, 14, 0), "20261212"), "20261215")  # sabado -> martes
        self.assertEqual(f(datetime(2026, 11, 30, 10, 0), "20261101"), "20261201")  # pasada -> calculada


def llm(estado, pedidos=None, validado="No"):
    return {"ModelName": "PedidoPienso",
            "ModelParms": {"Pedido": pedidos or [], "Estado": estado, "Validado": validado},
            "Message_text": "llm", "Message_voice": "llm"}


def turn(text, llm_json, prev=None, api=None):
    api = api or fake_pp_api()
    agent = PedidoPiensoAgent({"user_text": text, "previous_state": prev}, api)
    agent.set_llm_response(llm_json)
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result(), api


VALIDO = pedido("0001", ("CC-31", [(6000, 1), (4000, 2)]))


class FlowTest(unittest.TestCase):
    def test_full_order(self):
        out, api = turn("granja 1, seis mil de crecimiento 31 en el silo 1 y cuatro mil en el 2", llm("PP_CAPTURE", VALIDO))
        state = out["agent_state"]
        self.assertEqual(state["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertEqual(state["ModelParms"]["Validado"], "Si")
        self.assertIn("Total 10000 kg", out["reply"])
        self.assertEqual(api["created"], [])

        # en el "si" el LLM reordena las lineas: se crea lo que el usuario vio
        reordenado = copy.deepcopy(VALIDO)
        reordenado[0]["Lineas"][0]["LineasPienso"].reverse()
        out, api = turn("sí", llm("PP_CREATE", reordenado), prev=state)
        self.assertTrue(out["delete_conversation"])
        self.assertEqual(len(api["created"]), 1)
        self.assertEqual(api["created"][0]["lineas"],
                         [{"pienso": "CC-31", "kilos": 6000, "silo": "1"}, {"pienso": "CC-31", "kilos": 4000, "silo": "2"}])
        self.assertEqual(api["created"][0]["lote_granja"], "03")
        self.assertIn("Pedido 1000 creado", out["reply"])

    def test_no_create_without_confirm(self):
        out, api = turn("sí", llm("PP_CREATE", VALIDO, validado="Si"))
        self.assertEqual(api["created"], [])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")

    def test_yes_in_empty_capture_keeps_requesting_farm(self):
        prev = {
            "ModelName": "PedidoPienso",
            "ModelParms": {"Pedido": [], "Estado": "PP_CAPTURE", "Validado": "No"},
        }
        out, api = turn("sí", llm("PP_WAITING_REQUEST"), prev=prev)
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("¿Para qué granja es el pedido?", out["reply"])
        self.assertEqual(api["created"], [])

    def test_invalid_order_stays_in_capture(self):
        out, api = turn("granja 7", llm("PP_CREATE", pedido("0007", ("CC-31", [(6000, 1)])), validado="Si"))
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertEqual(out["agent_state"]["ModelParms"]["Validado"], "No")
        self.assertIn("no está vigente", out["reply"])
        self.assertFalse(out["delete_conversation"])
        self.assertEqual(api["created"], [])

    def test_exit_from_any_state(self):
        confirm, _ = turn("x", llm("PP_CAPTURE", VALIDO))
        for prev in (None, confirm["agent_state"]):
            for word in ("salir", "Cancelar", "terminar."):
                out, api = turn(word, llm("PP_CAPTURE", VALIDO), prev=prev)
                self.assertTrue(out["delete_conversation"], word)
                self.assertEqual(api["created"], [])

    def test_no_in_confirm_goes_back_to_capture(self):
        confirm, _ = turn("x", llm("PP_CAPTURE", VALIDO))
        out, api = turn("no", llm("PP_CONFIRM", VALIDO), prev=confirm["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Granja"], "0001")
        self.assertEqual(api["created"], [])

    def test_change_in_confirm_shows_new_summary(self):
        confirm, _ = turn("x", llm("PP_CAPTURE", VALIDO))
        nuevo = pedido("0001", ("CC-31", [(7000, 1)]))
        out, api = turn("mejor siete mil en el silo uno", llm("PP_CAPTURE", nuevo), prev=confirm["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertIn("Total 7000 kg", out["reply"])
        self.assertEqual(api["created"], [])

    def test_create_failure_does_not_announce_success(self):
        confirm, _ = turn("x", llm("PP_CAPTURE", VALIDO))
        out, _ = turn("sí", llm("PP_CREATE", VALIDO), prev=confirm["agent_state"],
                      api=fake_pp_api(fail={"create_pedido"}))
        self.assertNotIn("creado", out["reply"])
        self.assertFalse(out["delete_conversation"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")

    def test_broken_llm_json(self):
        for broken in (None, "texto", {"ModelParms": "x"}, {}):
            out, _ = turn("hola", broken)
            self.assertIn("No te he entendido", out["reply"])
        out, _ = turn("hola", llm("PP_INVENTADO", VALIDO))
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")

    def test_greeting_waits(self):
        out, _ = turn("hola", llm("PP_WAITING_REQUEST"))
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_WAITING_REQUEST")

    def test_llm_drops_order_keeps_previous(self):
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        self.assertIn("etapa 2", capture["reply"])  # mensaje informativo de la granja
        out, _ = turn("eh", llm("PP_CAPTURE", []), prev=capture["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Granja"], "0001")

    def test_info_states_keep_order(self):
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        for estado in ("PP_INFO_FARMS", "PP_INFO_SILOS", "PP_INFO_PROGRAM", "PP_INFO_PEDIDO"):
            out, api = turn("info", llm(estado, []), prev=capture["agent_state"])
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE", estado)
            self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Granja"], "0001")
            self.assertEqual(api["created"], [])
        self.assertIn("Silos de 0001", turn("silos", llm("PP_INFO_SILOS", []), prev=capture["agent_state"])[0]["reply"])



def kilos(p):
    return sum(float(lp["Kilos"]) for l in p["Lineas"] for lp in l["LineasPienso"])


GRANDE = pedido("0001", ("CC-31", [(12000, 1), (9000, 2), (9000, 3)]))  # 30000 kg, etapa 3 admite 30800


MADRES_60K = pedido("0006", ("CM-40", [(30000, 5), (30000, 6)]))  # 3 trozos de 20000, validos por si solos


class SplitTest(unittest.TestCase):
    def assert_split(self, pedidos, n, total):
        res = check(pedidos)
        self.assertEqual(code(res), "OK")
        self.assertEqual(len(res["pedidos"]), n)
        self.assertEqual(sum(kilos(p) for p in res["pedidos"]), total)
        for p in res["pedidos"]:
            self.assertTrue(KILOS_MIN_PEDIDO <= kilos(p) <= KILOS_MAX_PEDIDO, kilos(p))
            self.assertEqual(code(check([p])), "OK")  # cada trozo es valido por si solo
        return res

    def test_split(self):
        self.assertEqual(len(check(VALIDO)["pedidos"]), 1)
        res = self.assert_split(GRANDE, 2, 30000)
        self.assertEqual([kilos(p) for p in res["pedidos"]], [15000, 15000])
        # 1 kg sobre el maximo: reparto a partes iguales, ningun trozo cae por debajo de 5000
        res = self.assert_split(pedido("0006", ("CM-40", [(15000, 5), (12001, 6)])), 2, 27001)
        self.assertEqual([kilos(p) for p in res["pedidos"]], [13501, 13500])
        # dividir no salta la capacidad: se comprueba sobre el total antes de partir
        res = check(pedido("0001", ("CC-31", [(30000, 1)]), ("CC-41", [(30000, 2)])))
        self.assertEqual(code(res), "SILO_OVER_CAPACITY")

    def test_split_many(self):
        data = load_snapshot()
        for s in data["silos"]["0006"]:
            s["Capacidad"] = 40000
        res = validate_pedido(MADRES_60K, fake_pp_api(data), ahora=AHORA)
        self.assertEqual(code(res), "OK")
        self.assertEqual([kilos(p) for p in res["pedidos"]], [20000, 20000, 20000])
        self.assertEqual({p["Granja"] for p in res["pedidos"]}, {"0006"})

    def test_split_mixed_stages_rejected(self):
        # 0001: el total pasa de etapa 3 a 4, pero los trozos con CC-41 no llevan bastante CC-31 por si solos
        data = load_snapshot()
        for s in data["silos"]["0001"]:
            s["Capacidad"] = 40000
        res = validate_pedido(pedido("0001", ("CC-31", [(30000, 1)]), ("CC-41", [(30000, 2)])),
                              fake_pp_api(data), ahora=AHORA)
        self.assertEqual(code(res), "SPLIT_INVALID")

    def test_split_rejects_part_below_stage_min(self):
        # 0005 etapa 2 (Real 4800, minimo 8625): el total vale, pero el 2o trozo solo lleva CC-31
        res = check(pedido("0005", ("CC-21", [(5000, 5)]), ("CC-31", [(8000, 4), (10000, 3), (7000, 5)]), lote="03"))
        self.assertEqual(code(res), "SPLIT_INVALID")
        self.assertEqual(len(res["pedidos"]), 1)

    def test_split_parts_rejoin(self):
        partes = check(GRANDE)["pedidos"]  # silo 2 queda repartido entre los dos trozos
        self.assertEqual(check(partes)["pedido"]["Lineas"], check(GRANDE)["pedido"]["Lineas"])


class SplitFlowTest(unittest.TestCase):
    def test_creates_all_parts_once(self):
        confirm, _ = turn("x", llm("PP_CAPTURE", GRANDE))
        self.assertIn("En 2 pedidos: 15000 + 15000 kg", confirm["reply"])
        self.assertEqual(len(confirm["agent_state"]["ModelParms"]["Pedido"]), 2)
        out, api = turn("sí", llm("PP_CREATE", GRANDE), prev=confirm["agent_state"])
        self.assertEqual([c["kilos_totales"] for c in api["created"]], [15000, 15000])
        self.assertIn("Pedidos 1000, 1001 creados: 30000 kg", out["reply"])
        self.assertTrue(out["delete_conversation"])

    def test_partial_failure_retry_does_not_duplicate(self):
        data = load_snapshot()
        for s in data["silos"]["0006"]:
            s["Capacidad"] = 40000
        tres = MADRES_60K
        confirm, _ = turn("x", llm("PP_CAPTURE", tres), api=fake_pp_api(data))

        api = fake_pp_api(data)
        real_create, llamadas = api["create_pedido"], []

        def create_falla_2(*a, **kw):
            llamadas.append(1)
            if len(llamadas) == 2:
                raise RuntimeError("500")
            return real_create(*a, **kw)
        api["create_pedido"] = create_falla_2
        out, _ = turn("sí", llm("PP_CREATE", tres), prev=confirm["agent_state"], api=api)
        self.assertIn("Creados: 1000. Faltan 2 pedidos", out["reply"])
        self.assertFalse(out["delete_conversation"])
        self.assertEqual(len(api["created"]), 1)

        out, api2 = turn("sí", llm("PP_CREATE", tres), prev=out["agent_state"], api=fake_pp_api(data))
        self.assertEqual(len(api2["created"]), 2)  # solo los 2 que faltaban
        self.assertTrue(out["delete_conversation"])
        self.assertEqual(len(out["agent_state"]["ModelParms"]["Creados"]), 3)

    def test_info_lists_max_five(self):
        out, _ = turn("granjas", llm("PP_INFO_FARMS", []))
        filas = out["reply"].split("\n")[1:]
        self.assertLessEqual(len([f for f in filas if not f.startswith("(+")]), 5)
        self.assertIn("más)", out["reply"])


class GuidedFlowTest(unittest.TestCase):
    """Conversa real del pedido 47 (8 turnos) rehecha: el agente propone y el usuario solo acepta."""

    def test_order_47_in_three_turns(self):
        out, _ = turn("Pide pienso para la granja 1", llm("PP_CAPTURE", pedido("0001")))
        self.assertIn("faltan 2900 kg de CC-21", out["reply"])  # pendiente = Prevista - Real
        self.assertIn("te propongo 5000", out["reply"])  # subido al mínimo por pedido
        self.assertIn("¿En qué silo o silos los pongo?", out["reply"])  # el silo nunca se elige por él
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")

        # El LLM copia la Sugerencia con el silo dicho (prompt: "la acepta con un cambio")
        out, api = turn("En el silo 1.", llm("PP_CAPTURE", pedido("0001", ("CC-21", [("", "1")]), lote="03")),
                        prev=out["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertIn("CC-21 5000 kg silo 1", out["reply"])
        self.assertEqual(api["created"], [])  # aceptar la propuesta nunca crea

        out, api = turn("Sí, sí.", llm("PP_CREATE", pedido("0001", lote="03")), prev=out["agent_state"])
        self.assertEqual([l["kilos"] for l in api["created"][0]["lineas"]], [5000])
        self.assertTrue(out["delete_conversation"])

    def test_ask_agent_to_decide_in_first_message(self):
        out, api = turn("Pide lo que falta para Los Almendros", llm("PP_CAPTURE", pedido("los almendros")))
        # Propone los kilos pero pregunta el silo (no repregunta la granja ni si es pedido o recordatorio)
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertTrue(out["reply"].startswith("Los Almendros (engorde), etapa 2: faltan 2900 kg de CC-21."))
        self.assertIn("¿En qué silo o silos los pongo?", out["reply"])
        self.assertNotIn("silo 1", out["reply"])
        self.assertEqual(api["created"], [])

    def test_plain_yes_without_offer_does_not_fill(self):
        out, _ = turn("sí", llm("PP_CAPTURE", pedido("0001")))  # no hubo propuesta antes
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        offer = out["agent_state"]
        for texto in ("no", "no apruebes nada", "espera"):
            out, _ = turn(texto, llm("PP_CAPTURE", pedido("0001")), prev=offer)
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE", texto)

    def test_questions_and_own_numbers_are_not_acceptance(self):
        offer, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        offer = offer["agent_state"]
        for texto in ("¿qué me sugieres?", "que me recomiendas", "sí, 6000 en el silo 2"):
            out, _ = turn(texto, llm("PP_CAPTURE", pedido("0001")), prev=offer)
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE", texto)

    def test_offer_survives_an_info_question(self):
        offer, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        info, _ = turn("¿qué silos hay?", llm("PP_INFO_SILOS", []), prev=offer["agent_state"])
        out, api = turn("vale", llm("PP_CAPTURE", pedido("0001")), prev=info["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("¿En qué silo o silos los pongo?", out["reply"])  # aceptada: solo falta el silo
        self.assertEqual(api["created"], [])

    def test_full_stage_proposes_next_stage(self):
        out, _ = turn("granja 9", llm("PP_CAPTURE", pedido("0009")))  # etapa 3: solo admite 2000 kg
        self.assertIn("casi llena", out["reply"])
        self.assertIn("CC-41", out["reply"])

    def test_full_stage_below_min_proposes_mixed_order(self):
        # PP-10b (review hackeps-79): etapa 3 de 0009 sin mínimo y con solo 1500 kg de hueco
        data = load_snapshot()
        row = next(r for r in data["program"]["0009"]["rows"] if str(r["Etapa"]) == "3")
        row.update(Desvio=1, DesvioInf=1, Real=float(row["Prevista"]) * 0.99 - 1000)
        res = check(pedido("0009"), fake_pp_api(data))
        sug = res["info"]["sugerencia"]
        self.assertEqual([l["Pienso"] for l in sug], ["CC-31", "CC-41"])
        self.assertIn("mezcla las dos etapas", res["problem"]["text"])
        self.assertEqual([lp["Silo"] for l in sug for lp in l["LineasPienso"]], ["", ""])  # sin silo
        mixed = check([dict(pedido("0009")[0], Lineas=con_silos(sug, "1"))], fake_pp_api(data))
        self.assertEqual(code(mixed), "OK")
        self.assertEqual(kilos(mixed["pedido"]), KILOS_MIN_PEDIDO)

    def test_every_proposal_is_a_valid_order(self):
        snap = load_snapshot()
        for farm in snap["farms"]:
            info = check(pedido(farm["Granja"]))["info"] or {}
            if info.get("sugerencia"):
                # el usuario dice todos los silos de la granja: el reparto cumple capacidades y límites
                todos = " y ".join(info["silos"])
                res = check([dict(pedido(farm["Granja"])[0], Lineas=con_silos(info["sugerencia"], todos))])
                self.assertEqual(code(res), "OK", farm["Granja"])
                for parte in res["pedidos"]:
                    self.assertLessEqual(kilos(parte), KILOS_MAX_PEDIDO)

    def test_info_pedido_uses_captured_farm(self):
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        out, _ = turn("¿Cuántos pedidos tengo?", llm("PP_INFO_PEDIDO", []), prev=capture["agent_state"])
        self.assertIn("Pedido en curso: granja 0001, lote 03", out["reply"])
        self.assertNotIn("¿Para qué granja?", out["reply"])
        out, _ = turn("¿Cuántos pedidos tengo?", llm("PP_INFO_PEDIDO", []))  # sin pedido en curso: historial
        self.assertEqual(out["reply"], "No hay pedidos hechos desde el reloj.\n¿Para qué granja quieres pedir?")

    def test_info_limites_gives_numbers(self):
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        out, api = turn("¿Cuál es el máximo?", llm("PP_INFO_LIMITES", []), prev=capture["agent_state"])
        self.assertIn("Mínimo 5000 kg", out["reply"])
        self.assertIn("CC-21 de 5000 a 5900 kg", out["reply"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Granja"], "0001")
        self.assertEqual(api["created"], [])

    def test_under_min_and_over_max_explain_range(self):
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")))
        for k in (2900, 6000):
            out, _ = turn("x", llm("PP_CAPTURE", pedido("0001", ("CC-21", [(k, 1)]))), prev=capture["agent_state"])
            self.assertIn("puedes pedir de 5000 a 5900 kg", out["reply"], k)

    def test_silo_with_two_feeds_asks_which(self):
        # Datos reales: 0006 silo 2 y 0011 silo 4 llevan dos piensos. Sin pienso se pregunta cuál,
        # sin repetir silo ni kilos, y la respuesta completa el pedido conservando lo dicho.
        for granja, silo, piensos in (("0006", 2, "CM-30 o CM-20"), ("0011", 4, "CM-40 o CM-30")):
            out, api = turn("6000 al silo {}".format(silo), llm("PP_CAPTURE", pedido(granja, ("", [(6000, silo)]))))
            self.assertEqual(out["reply"], "¿{} para el silo {}?".format(piensos, silo))
            linea = out["agent_state"]["ModelParms"]["Pedido"][0]["Lineas"][0]
            self.assertEqual(linea["LineasPienso"], [{"Kilos": "6000", "Silo": str(silo)}])
            elegido = piensos.split(" o ")[0]
            out, _ = turn(elegido, llm("PP_CAPTURE", pedido(granja, (elegido, [(6000, silo)]))),
                          prev=out["agent_state"])
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM", out["reply"])
            self.assertEqual(api["created"], [])

    def test_silo_with_one_feed_uses_it(self):
        res = check(pedido("0006", ("", [(6000, 1)])))
        self.assertEqual(code(res), "OK", res["problem"])
        self.assertEqual(res["pedido"]["Lineas"][0]["Pienso"], "CM-20")


class InsightsTest(unittest.TestCase):
    """Datos híbridos: lote y programa de Brain (snapshot) + clima y pedidos del reloj (SQLite, aquí fakes)."""

    def test_lote_engorde_estimates_stage(self):
        snap = load_snapshot()
        info = insights.lote(snap["lots"]["0001"], snap["program"]["0001"]["rows"], hoy=date(2026, 11, 28))
        self.assertEqual((info["lotes"], info["animales"], info["dias"]), (["03"], 1420, 131))
        self.assertEqual((info["total"], round(info["kg_animal"], 1), info["etapa"], info["pienso"]),
                         (14550, 10.2, 2, "CC-21"))
        self.assertEqual((info["pendiente"], info["dias_etapa"]), (2900, 27))  # 2900 / (14550/131) = 26,1

    def test_lote_two_lots_no_estimate_and_full_stage_names_next(self):
        snap = load_snapshot()
        info = insights.lote(snap["lots"]["0002"], snap["program"]["0002"]["rows"], hoy=date(2026, 11, 28))
        self.assertEqual((info["animales"], info["etapa"], info["dias_etapa"]), (2350, 3, None))
        info = insights.lote(snap["lots"]["0009"], snap["program"]["0009"]["rows"], hoy=date(2026, 11, 28))
        self.assertEqual((info["etapa"], info["pendiente"], info["siguiente"]), (3, 0, "CC-41"))

    def test_lote_madres_and_no_active_lot(self):
        snap = load_snapshot()
        info = insights.lote(snap["lots"]["0006"], snap["program"]["0006"]["rows"], hoy=date(2026, 11, 28))
        self.assertEqual((info["animales"], "kg_animal" in info), (630, False))
        self.assertIsNone(insights.lote(snap["lots"]["0004"], snap["program"]["0004"]["rows"]))

    def test_info_lote_reply_with_heat(self):
        api = fake_pp_api()
        api["weather"] = lambda localidad: [{"fecha": "2026-11-29", "tmax": 33.4, "tmin": 20}] if localidad == "LLEIDA" else []
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001")), api=api)
        out, _ = turn("¿cómo va el lote?", llm("PP_INFO_LOTE", []), prev=capture["agent_state"], api=api)
        self.assertIn("Lote 03 de 0001: 1420 animales", out["reply"])
        self.assertIn("Etapa 2 (CC-21): faltan 2900 kg", out["reply"])
        self.assertIn("Calor: 33 °C el 29/11", out["reply"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Granja"], "0001")  # el pedido sigue
        self.assertEqual(api["created"], [])

    def test_info_lote_without_local_data(self):
        out, _ = turn("¿cómo va el lote de la granja seis?", llm("PP_INFO_LOTE", pedido("0006")))
        self.assertIn("630 madres", out["reply"])
        self.assertIn("Brain no da consumo", out["reply"])

    def test_historial_lists_watch_orders(self):
        api = fake_pp_api()
        api["watch_orders"] = lambda granja=None: [
            {"ts": 1795896000, "ids": "58", "granja": "0001", "kilos": 5000.0, "piensos": ["CC-21"]}]
        out, _ = turn("¿qué pedidos he hecho?", llm("PP_INFO_HISTORIAL", []), api=api)
        self.assertTrue(out["reply"].startswith("Pedidos desde el reloj:\n58 · 0001 · 5000 kg CC-21 · "))
        self.assertEqual(out["voice_reply"], "Tienes un pedido hecho desde el reloj. Te lo muestro.")


class ConversationRobustnessTest(unittest.TestCase):
    """Casos reales del reloj (28-29/11): alucinaciones del reconocimiento de voz, un pienso que no existe
    que se quedaba atascado, peticiones de otro agente y ruido en la confirmación."""

    def _confirmar(self):
        out, _ = turn("granja 1, seis mil de crecimiento 31 en el silo 1 y cuatro mil en el 2", llm("PP_CAPTURE", VALIDO))
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        return out["agent_state"]

    def test_asr_hallucination_changes_nothing(self):
        out, api = turn("Gracias. SEÑOR PRESIDENTE. Gracias, señoría.", llm("PP_CAPTURE", pedido("0001")))
        self.assertEqual(out["reply"], "No te he oído bien. Repítelo, por favor.")
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"], [])
        out, api = turn("eh", llm("PP_CREATE", VALIDO, validado="Si"), prev=self._confirmar())
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertIn("¿Confirmo el pedido? Di sí o no", out["reply"])
        self.assertEqual(api["created"], [])

    def test_confirm_needs_a_clear_yes(self):
        state = self._confirmar()
        for frase in ("me va bien", "no sé", "gracias señor presidente, me parece"):
            out, api = turn(frase, llm("PP_CREATE", VALIDO), prev=state)
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM", frase)
            self.assertIn("Di sí o no", out["reply"], frase)
            self.assertEqual(api["created"], [], frase)
        out, api = turn("Sí, confírmalo", llm("PP_CREATE", VALIDO), prev=state)
        self.assertEqual(len(api["created"]), 1)

    def test_negative_kilos_are_asked_again(self):
        out, _ = turn("granja 1, menos cinco mil kilos de CC-21 al silo 1", llm("PP_CAPTURE", pedido("0001", ("CC-21", [(5000, 1)]))))
        self.assertIn("mayor que cero", out["reply"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Lineas"][0]["LineasPienso"][0]["Kilos"], "")

    def test_unknown_feed_is_dropped_and_options_listed(self):
        out, _ = turn("granja 8, diez kilos de pienso para conejo", llm("PP_CAPTURE", pedido("0008", ("conejo", [(10, "")]))))
        self.assertTrue(out["reply"].startswith("No hay ningún pienso 'conejo'."), out["reply"])
        self.assertIn("silo 1: CM-20", out["reply"])
        linea = out["agent_state"]["ModelParms"]["Pedido"][0]["Lineas"][0]
        self.assertEqual((linea["Pienso"], linea["LineasPienso"][0]["Kilos"]), ("", "10"))
        # La frase siguiente ya no tropieza con 'conejo'.
        sigue, _ = turn("quiero pienso para mis cerditos", llm("PP_CAPTURE", out["agent_state"]["ModelParms"]["Pedido"]),
                        prev=out["agent_state"])
        self.assertNotIn("conejo", sigue["reply"])

    def test_other_agent_request_is_redirected(self):
        capture, _ = turn("granja 8", llm("PP_CAPTURE", pedido("0008")))
        out, api = turn("Avísame en un minuto.", llm("PP_CAPTURE", pedido("0008")), prev=capture["agent_state"])
        self.assertTrue(out["reply"].startswith("Eso es un recordatorio. Di «salir» y elige Recordatorios."))
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["Granja"], "0008")
        self.assertEqual(api["created"], [])

    def test_feed_question_answers_in_plain_words(self):
        out, _ = turn("¿qué piensos tienes?", llm("PP_INFO_PROGRAM", pedido("0008")))
        self.assertTrue(out["reply"].startswith("Granja 0008: cada silo lleva su pienso.\nSilo 1: CM-20"), out["reply"])
        out, _ = turn("¿qué pienso toca?", llm("PP_INFO_PROGRAM", pedido("0001")))
        self.assertIn("Etapa 2 CC-21: 9100 de 12000 kg (ahora)", out["reply"])
        self.assertNotIn("Programa", out["reply"])


# Pre-orden del exemplo §6 de SDD_PREVISION: 0001 Los Almendros, 5000 kg de CC-21 en el silo 1.
PREORDEN = {"id": 7, "granja": "0001", "nombre": "Los Almendros", "kilos": 5000, "dias_hasta_vacio": 1.8,
            "lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "5000", "Silo": "1"}]}]}


class PreordenTest(unittest.TestCase):
    """SDD_PREVISION §8: la conversación nueva empieza por la pre-orden; solo un "sí" claro la crea (I6)."""

    def _oferta(self, preorden=PREORDEN):
        api = fake_pp_api(preorden=preorden)
        out, _ = turn("quiero hacer un pedido", llm("PP_WAITING_REQUEST"), api=api)
        return out, api

    def test_preorden_offer_on_new_conversation(self):
        out, api = self._oferta()
        parms = out["agent_state"]["ModelParms"]
        self.assertEqual((parms["Estado"], parms["Validado"], parms["PreordenId"]), ("PP_CONFIRM", "Si", 7))
        self.assertEqual(parms["Pedido"][0]["Lineas"][0]["LineasPienso"], [{"Kilos": "5000", "Silo": "1"}])
        self.assertTrue(out["reply"].startswith("Tengo preparado un pedido para Los Almendros:\nCC-21 5000 kg silo 1"),
                        out["reply"])
        self.assertTrue(out["reply"].endswith("Te quedarías sin pienso en 1 día. ¿Lo confirmo? Di sí o no."), out["reply"])  # 1,8 -> piso, como el recordatorio
        self.assertEqual((api["created"], api["marcadas"]), ([], []))

    def test_preorden_yes_creates_one_and_marks_accepted(self):
        out, api = self._oferta()
        state = out["agent_state"]
        # ruido y frases vagas: el PreordenId sobrevive y no se crea nada (I6)
        for frase in ("eh", "me va bien", "no sé"):
            out, _ = turn(frase, llm("PP_CREATE", copy.deepcopy(state["ModelParms"]["Pedido"])), prev=state, api=api)
            self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM", frase)
            self.assertEqual(out["agent_state"]["ModelParms"]["PreordenId"], 7, frase)
            self.assertIn("Di sí o no", out["reply"], frase)
            self.assertEqual((api["created"], api["marcadas"]), ([], []), frase)
            state = out["agent_state"]
        out, _ = turn("sí", llm("PP_CREATE", VALIDO), prev=state, api=api)
        self.assertEqual(len(api["created"]), 1)
        self.assertEqual(api["created"][0]["lineas"], [{"pienso": "CC-21", "kilos": 5000, "silo": "1"}])
        self.assertEqual(api["marcadas"], [(7, "aceptada", 1000, "0001")])
        self.assertTrue(out["delete_conversation"])

    def test_preorden_no_discards_and_clears(self):
        out, api = self._oferta()
        out, _ = turn("no", llm("PP_CONFIRM", out["agent_state"]["ModelParms"]["Pedido"]), prev=out["agent_state"], api=api)
        parms = out["agent_state"]["ModelParms"]
        self.assertEqual((parms["Estado"], parms["Pedido"], "PreordenId" in parms), ("PP_CAPTURE", [], False))
        self.assertEqual(out["reply"], "De acuerdo. ¿Qué quieres pedir?")
        self.assertEqual((api["created"], api["marcadas"]), ([], [(7, "descartada", None, "0001")]))

    def test_preorden_other_farm_or_own_lines_skip_offer(self):
        for frase, pedidos in (("pedido para la granja 9", pedido("0009")),
                               ("granja 1, seis mil de crecimiento 31 en el silo 1 y cuatro mil en el 2", VALIDO)):
            api = fake_pp_api(preorden=PREORDEN)
            out, _ = turn(frase, llm("PP_CAPTURE", pedidos), api=api)
            self.assertNotIn("PreordenId", out["agent_state"]["ModelParms"], frase)
            self.assertNotIn("Tengo preparado", out["reply"], frase)
            self.assertEqual(api["marcadas"], [], frase)  # sigue pendiente
        self.assertIn("Total 10000 kg", out["reply"])

    def test_preorden_invalid_is_expired_not_offered(self):
        caducada = copy.deepcopy(PREORDEN)
        caducada["lineas"][0]["LineasPienso"][0]["Silo"] = "7"
        out, api = self._oferta(caducada)
        self.assertNotIn("PreordenId", out["agent_state"]["ModelParms"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_WAITING_REQUEST")
        self.assertEqual(api["marcadas"], [(7, "caducada", None, "0001")])

    def test_preorden_marks_real_sqlite_only_for_its_farm(self):
        """serve.py wiring: the agent passes the validated order's farm; a forged PreordenId of another farm stays."""
        import json, os, sqlite3, tempfile
        import prevision
        from tools.unoq.collector import SCHEMA
        db = os.path.join(tempfile.mkdtemp(), "p.db")
        with sqlite3.connect(db) as con:
            con.executescript(SCHEMA)
            con.executemany("INSERT INTO preorden (id, ts, granja, lineas, kilos, estado) VALUES (?,1,?,?,5000,'pendiente')",
                            [(7, "0001", json.dumps(PREORDEN["lineas"])), (8, "0002", "[]")])
        con.close()
        real = lambda id, estado, pedido_id=None, granja=None: prevision.preorden_marcar(db, id, estado, pedido_id, granja)
        out, api = self._oferta()
        api["preorden_marcar"] = real
        turn("sí", llm("PP_CREATE", VALIDO), prev=out["agent_state"], api=api)
        out, api = self._oferta()
        api["preorden_marcar"] = real
        forged = copy.deepcopy(out["agent_state"])
        forged["ModelParms"]["PreordenId"] = 8  # client state is public: points at the 0002 pre-order
        turn("sí", llm("PP_CREATE", VALIDO), prev=forged, api=api)
        with sqlite3.connect(db) as con:
            rows = con.execute("SELECT id, estado, pedido_id FROM preorden ORDER BY id").fetchall()
        con.close()
        self.assertEqual(rows, [(7, "aceptada", "1000"), (8, "pendiente", None)])

    def test_without_preorden_key_unchanged(self):
        out, api = turn("quiero hacer un pedido", llm("PP_WAITING_REQUEST"))
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_WAITING_REQUEST")
        self.assertNotIn("preorden_pendiente", api)


class CambioDeGranjaTest(unittest.TestCase):
    """Conversación real (29/11 09:33-09:40): pedido de la granja 6 (lote 04, CM-30) abierto en confirmación;
    después "Quiero pedir pienso para la granja 1" y el LLM copió el lote 04 y las líneas a la granja 1."""

    def test_switching_farm_drops_the_old_farms_lot_and_lines(self):
        capture, _ = turn("6000 al silo 2 de la granja 6", llm("PP_CAPTURE", pedido("0006", ("CM-30", [(6000, 2)]), lote="04")))
        self.assertEqual(capture["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        copiado = pedido("1", ("CM-30", [(6000, 2)]), lote="04")  # lo que devolvió el LLM
        out, api = turn("Quiero pedir pienso para la granja 1.", llm("PP_CAPTURE", copiado), prev=capture["agent_state"])
        self.assertNotIn("lote 04", out["reply"])
        self.assertNotIn("CM-30", out["reply"])
        nuevo = out["agent_state"]["ModelParms"]["Pedido"][0]
        self.assertEqual((nuevo["Granja"], nuevo["LoteGranja"]), ("0001", "03"))
        self.assertEqual(api["created"], [])

    def test_same_farm_said_differently_keeps_everything(self):
        capture, _ = turn("granja 1", llm("PP_CAPTURE", pedido("0001", ("CC-21", [(5000, 1)]), lote="03")))
        out, _ = turn("los almendros", llm("PP_CAPTURE", pedido("los almendros", ("CC-21", [(5000, 1)]), lote="03")),
                      prev=capture["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")

    def test_lot_said_in_the_same_sentence_is_kept(self):
        capture, _ = turn("granja 2", llm("PP_CAPTURE", pedido("0002", lote="02")))
        out, _ = turn("ahora la granja 1, lote 03", llm("PP_CAPTURE", pedido("1", lote="03")), prev=capture["agent_state"])
        self.assertEqual(out["agent_state"]["ModelParms"]["Pedido"][0]["LoteGranja"], "03")


class ConsultaDuranteConfirmacionTest(unittest.TestCase):
    """Prueba por curl (29/11 09:58, A14): en "¿Confirmo?" se preguntó "¿Qué granjas tengo?" y el pedido perdió
    las líneas; "¿Cómo va el pedido?" volvía a proponer de cero."""

    def _confirmar(self):
        out, _ = turn("granja 1, 5000 kilos de CC-21 al silo 1", llm("PP_CAPTURE", pedido("0001", ("CC-21", [(5000, 1)]))))
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        return out["agent_state"]

    def test_info_questions_keep_the_order_and_the_confirmation(self):
        state = self._confirmar()
        for frase, estado, granja_llm in (("¿Qué granjas tengo?", "PP_INFO_FARMS", "0001"),
                                          ("¿Cuántos silos tiene la granja 2?", "PP_INFO_SILOS", "2"),
                                          ("¿Qué pienso toca en la granja 1?", "PP_INFO_PROGRAM", "1")):
            out, api = turn(frase, llm(estado, pedido(granja_llm)), prev=state)
            parms = out["agent_state"]["ModelParms"]
            self.assertEqual((parms["Estado"], parms["Validado"]), ("PP_CONFIRM", "Si"), frase)
            self.assertEqual(parms["Pedido"][0]["Lineas"][0]["Pienso"], "CC-21", frase)
            self.assertTrue(out["reply"].endswith("¿Confirmo el pedido? Di sí o no."), frase)
            state = out["agent_state"]
        self.assertIn("Silos de 0002", turn("¿Cuántos silos tiene la granja 2?", llm("PP_INFO_SILOS", pedido("2")),
                                            prev=self._confirmar())[0]["reply"])
        out, _ = turn("¿Cómo va el pedido?", llm("PP_INFO_PEDIDO", pedido("0001")), prev=state)
        self.assertIn("CC-21 5000 kg silo 1", out["reply"])
        out, api = turn("sí", llm("PP_CREATE", pedido("0001")), prev=out["agent_state"])
        self.assertEqual(len(api["created"]), 1)

    def test_info_question_while_capturing_keeps_partial_order(self):
        cap, _ = turn("granja 6, 6000 al silo 2", llm("PP_CAPTURE", pedido("0006", ("", [(6000, 2)]))))
        out, _ = turn("¿Qué granjas tengo?", llm("PP_INFO_FARMS", pedido("0006")), prev=cap["agent_state"])
        linea = out["agent_state"]["ModelParms"]["Pedido"][0]["Lineas"][0]
        self.assertEqual(linea["LineasPienso"][0]["Kilos"], "6000")
        self.assertEqual(out["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")


if __name__ == "__main__":
    unittest.main()
