import unittest
from datetime import datetime, timedelta

from Recordatorios.ReminderAgent import ReminderAgent, now_spain


class FakeReminderBrain:
    def __init__(self, fail_create=False):
        self.fail_create = fail_create
        self.created = []
        self.cancelled = []
        self.active = [
            {"reminder_id": "r1", "text": "Pienso", "scheduled_at": "2099-01-01T09:00:00"},
            {"reminder_id": "r2", "text": "", "scheduled_at": "2099-01-02T10:30:00"},
        ]

    def api(self):
        return {
            "create_reminder": self.create_reminder,
            "list_reminders": lambda include_closed=False, limit=10: {"count": len(self.active), "reminders": self.active},
            "cancel_reminder": self.cancel_reminder,
        }

    def create_reminder(self, text, scheduled_at, tone="tono1", metadata=None):
        if self.fail_create:
            raise RuntimeError("brain down")
        self.created.append((text, scheduled_at, tone))
        item = {"reminder_id": self.next_id(), "text": text, "scheduled_at": scheduled_at}
        self.active.append(item)  # like Brain: a created reminder is listed as active
        return {"reminder": item}

    def next_id(self):
        return "new%d" % len(self.created)

    def cancel_reminder(self, reminder_id):
        self.cancelled.append(reminder_id)
        return {"updated": True, "reminder": {"reminder_id": reminder_id}}


def turn(brain, state, user_text, estado, fecha="", hora="", texto="", tono="tono1", reminder_id=""):
    """One app.py cycle; `estado`/fields stand in for the LLM output."""
    agent = ReminderAgent({"user_text": user_text, "previous_state": state}, brain.api())
    agent.set_llm_response({
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": estado,
            "Validado": "Si",  # the LLM claiming validity must not matter
            "Reminder": {"ReminderId": reminder_id, "Texto": texto, "Fecha": fecha, "Hora": hora, "Tono": tono},
            "Lista": (state or {}).get("ModelParms", {}).get("Lista", []),
        },
        "Message_text": "llm",
        "Message_voice": "llm",
    })
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


def estado(result):
    return result["agent_state"]["ModelParms"]["Estado"]


class ReminderValidationTest(unittest.TestCase):
    def setUp(self):
        self.brain = FakeReminderBrain()
        self.fecha = (now_spain() + timedelta(days=1)).strftime("%d-%m-%Y")

    def test_rejects_impossible_dates_times_and_past(self):
        past = (now_spain() - timedelta(days=1)).strftime("%d-%m-%Y")
        for fecha, hora in (("31-02-2027", "10:00"), (self.fecha, "25:30"), (past, "10:00")):
            r = turn(self.brain, None, "x", "REM_CREATE", fecha=fecha, hora=hora)
            self.assertEqual(estado(r), "REM_CAPTURE", (fecha, hora))
        self.assertEqual(self.brain.created, [])

    def test_asr_hallucination_changes_nothing(self):
        r = turn(self.brain, None, "Avísame mañana a las 10", "REM_CAPTURE", fecha=self.fecha, hora="10:00")
        self.assertEqual(estado(r), "REM_CONFIRM")
        r2 = turn(self.brain, r["agent_state"], "Gracias, señor presidente.", "REM_CREATE", fecha=self.fecha, hora="10:00")
        self.assertEqual(estado(r2), "REM_CONFIRM")
        self.assertEqual(r2["reply"], "No te he oído bien. ¿Lo creo? Di sí o no.")
        self.assertEqual(self.brain.created, [])

    def test_missing_hour_asks_for_it(self):
        r = turn(self.brain, None, "recuerdame mañana", "REM_CREATE", fecha=self.fecha)
        self.assertEqual(estado(r), "REM_CAPTURE")
        self.assertIn("hora", r["reply"].lower())

    def test_alarm_without_text_and_invalid_tone_defaults(self):
        r = turn(self.brain, None, "avisame", "REM_CAPTURE", fecha=self.fecha, hora="10:00", tono="tono7")
        parms = r["agent_state"]["ModelParms"]
        self.assertEqual(parms["Estado"], "REM_CONFIRM")
        self.assertEqual(parms["Validado"], "Si")
        self.assertEqual(parms["Reminder"]["Tono"], "tono1")
        self.assertIn("Alarma sin texto", r["reply"])

    def test_spoken_tone_is_normalized(self):
        r = turn(self.brain, None, "x", "REM_CAPTURE", fecha=self.fecha, hora="10:00", tono="tono dos")
        self.assertEqual(r["agent_state"]["ModelParms"]["Reminder"]["Tono"], "tono2")


class ReminderConfirmationTest(unittest.TestCase):
    def setUp(self):
        self.brain = FakeReminderBrain()
        self.day = now_spain() + timedelta(days=1)
        self.fecha = self.day.strftime("%d-%m-%Y")
        self.confirm = turn(self.brain, None, "avisame mañana a las 10", "REM_CAPTURE",
                            fecha=self.fecha, hora="10:00", texto="Silo 2")["agent_state"]

    def test_create_without_prior_confirm_never_creates(self):
        brain = FakeReminderBrain()
        r = turn(brain, None, "si", "REM_CREATE", fecha=self.fecha, hora="10:00")
        self.assertEqual(estado(r), "REM_CONFIRM")
        self.assertEqual(brain.created, [])
        self.assertFalse(r["delete_conversation"])

    def test_yes_creates_the_confirmed_snapshot_despite_llm_drift(self):
        r = turn(self.brain, self.confirm, "Sí.", "REM_CREATE", fecha=self.fecha, hora="9:00", texto="")
        self.assertEqual(self.brain.created, [("Silo 2", self.day.strftime("%Y-%m-%d") + " 10:00", "tono1")])
        self.assertTrue(r["delete_conversation"])
        self.assertEqual(r["agent_state"]["ModelParms"]["Reminder"]["ReminderId"], "new1")

    def test_new_data_during_confirm_gives_new_summary(self):
        r = turn(self.brain, self.confirm, "mejor a las 11", "REM_CREATE", fecha=self.fecha, hora="11:00", texto="Silo 2")
        self.assertEqual(estado(r), "REM_CONFIRM")
        self.assertIn("11:00", r["reply"])
        self.assertEqual(self.brain.created, [])

    def test_no_keeps_snapshot_and_asks_what_to_change(self):
        r = turn(self.brain, self.confirm, "no", "REM_CAPTURE", fecha=self.fecha, hora="10:00", texto="Silo 2")
        self.assertEqual(estado(r), "REM_CAPTURE")
        self.assertIn("cambiar", r["reply"])
        self.assertEqual(self.brain.created, [])

    def test_brain_failure_does_not_announce_success(self):
        brain = FakeReminderBrain(fail_create=True)
        r = turn(brain, self.confirm, "si", "REM_CREATE", fecha=self.fecha, hora="10:00", texto="Silo 2")
        self.assertEqual(estado(r), "REM_CONFIRM")
        self.assertEqual(r["agent_state"]["ModelParms"]["Validado"], "Si")  # one "sí" retries
        self.assertNotIn("Creado", r["reply"])
        self.assertFalse(r["delete_conversation"])


    def test_resent_yes_does_not_duplicate(self):
        # the watch gives up (~23 s) and resends the same "sí" with the same previous_state
        first = turn(self.brain, self.confirm, "si", "REM_CREATE", fecha=self.fecha, hora="10:00", texto="Silo 2")
        again = turn(self.brain, self.confirm, "si", "REM_CREATE", fecha=self.fecha, hora="10:00", texto="Silo 2")
        self.assertEqual(len(self.brain.created), 1)
        self.assertTrue(again["delete_conversation"])
        self.assertEqual(again["agent_state"]["ModelParms"]["Reminder"]["ReminderId"],
                         first["agent_state"]["ModelParms"]["Reminder"]["ReminderId"])

    def test_reminder_id_zero_is_success(self):
        self.brain.next_id = lambda: 0
        r = turn(self.brain, self.confirm, "si", "REM_CREATE", fecha=self.fecha, hora="10:00", texto="Silo 2")
        self.assertIn("Creado", r["reply"])
        self.assertEqual(r["agent_state"]["ModelParms"]["Reminder"]["ReminderId"], "0")
        self.assertEqual(len(self.brain.created), 1)

    def test_list_failure_still_creates(self):
        api = self.brain.api()
        api["list_reminders"] = lambda **kw: (_ for _ in ()).throw(RuntimeError("down"))
        agent = ReminderAgent({"user_text": "si", "previous_state": self.confirm}, api)
        self.assertIsNone(agent.find_same_active({"Texto": "x"}, "2099-01-01 09:00:00"))


class ReminderExitListCancelTest(unittest.TestCase):
    def setUp(self):
        self.brain = FakeReminderBrain()

    def test_exit_even_when_llm_misses_it(self):
        for text in ("Salir.", "terminar", "cancelar"):
            r = turn(self.brain, None, text, "REM_CAPTURE")
            self.assertTrue(r["delete_conversation"], text)
            self.assertEqual(estado(r), "REM_EXIT")

    def test_list_then_cancel_only_known_ids(self):
        listed = turn(self.brain, None, "que recordatorios tengo", "REM_INFO_LIST")
        self.assertEqual(len(listed["agent_state"]["ModelParms"]["Lista"]), 2)
        self.assertIn("1.", listed["reply"])

        r = turn(self.brain, listed["agent_state"], "cancela el 9", "REM_CANCEL", reminder_id="inventado")
        self.assertEqual(self.brain.cancelled, [])
        self.assertIn("¿Cuál cancelo?", r["reply"])

        r = turn(self.brain, listed["agent_state"], "cancela el 2", "REM_CANCEL", reminder_id="r2")
        self.assertEqual(self.brain.cancelled, ["r2"])
        self.assertIn("Cancelado", r["reply"])
        self.assertEqual(self.brain.created, [])

    def test_cancel_with_zero_one_or_two_matches(self):
        # 2 matches: the LLM cannot pick one, sends no id -> ask which, cancel nothing.
        r = turn(self.brain, None, "cancela el recordatorio", "REM_CANCEL")
        self.assertEqual(self.brain.cancelled, [])
        self.assertIn("¿Cuál cancelo?", r["reply"])
        # 1 match: cancel exactly that one.
        r = turn(self.brain, r["agent_state"], "el de las 9", "REM_CANCEL", reminder_id="r1")
        self.assertEqual(self.brain.cancelled, ["r1"])
        self.assertIn("Cancelado", r["reply"])
        # 0 matches: nothing active -> say so, cancel nothing.
        self.brain.active = []
        r = turn(self.brain, r["agent_state"], "cancela el de las 9", "REM_CANCEL", reminder_id="r1")
        self.assertEqual(self.brain.cancelled, ["r1"])
        self.assertIn("No tienes recordatorios activos", r["reply"])

    def test_listing_does_not_change_reminder_in_capture(self):
        day = (now_spain() + timedelta(days=1)).strftime("%d-%m-%Y")
        cap = turn(self.brain, None, "recuerdame pienso manana", "REM_CAPTURE", fecha=day, texto="Pienso")
        captured = cap["agent_state"]["ModelParms"]["Reminder"]
        for st in ("REM_INFO_LIST", "REM_CANCEL"):
            r = turn(self.brain, cap["agent_state"], "que recordatorios tengo", st)  # LLM drops the Reminder
            self.assertEqual(r["agent_state"]["ModelParms"]["Reminder"], captured, st)
        self.assertEqual(self.brain.created, [])


class HoraPasadaYOtroAgenteTest(unittest.TestCase):
    """Conversación real (29/11 10:14-10:18): "alarma en 30 segundos" quedó en 10:15; tras pasar la hora,
    cada frase (incluso preguntas de granjas) respondía "10:15 ya ha pasado. Dime una fecha futura"."""

    def setUp(self):
        self.brain = FakeReminderBrain()

    def _estado_con(self, momento, estado="REM_CAPTURE", validado="No"):
        return {"ModelName": "Recordatorios", "ModelParms": {
            "Estado": estado, "Validado": validado, "Lista": [],
            "Reminder": {"ReminderId": "", "Texto": "", "Fecha": momento.strftime("%d-%m-%Y"),
                         "Hora": momento.strftime("%H:%M"), "Tono": "tono1"}}}

    def test_past_reminder_is_discarded_once(self):
        pasado = now_spain() - timedelta(minutes=3)
        r = turn(self.brain, self._estado_con(pasado), "quiero otra cosa", "REM_WAITING_REQUEST",
                 fecha=pasado.strftime("%d-%m-%Y"), hora=pasado.strftime("%H:%M"))
        self.assertIn("ya pasó y lo he descartado", r["reply"])
        self.assertEqual((estado(r), r["agent_state"]["ModelParms"]["Reminder"]["Hora"]), ("REM_WAITING_REQUEST", ""))
        r2 = turn(self.brain, r["agent_state"], "¿qué puedo hacer?", "REM_WAITING_REQUEST")
        self.assertNotIn("ya ha pasado", r2["reply"])
        self.assertEqual(self.brain.created, [])

    def test_past_reminder_at_confirmation_is_discarded_too(self):
        pasado = now_spain() - timedelta(minutes=1)
        r = turn(self.brain, self._estado_con(pasado, "REM_CONFIRM", "Si"), "sí", "REM_CREATE",
                 fecha=pasado.strftime("%d-%m-%Y"), hora=pasado.strftime("%H:%M"))
        self.assertIn("ya pasó", r["reply"])
        self.assertEqual(self.brain.created, [])

    def test_farm_questions_are_redirected_and_stale_reminder_dropped(self):
        pasado = now_spain() - timedelta(minutes=2)
        r = turn(self.brain, self._estado_con(pasado), "¿Cómo va la Granja 9?", "REM_WAITING_REQUEST",
                 fecha=pasado.strftime("%d-%m-%Y"), hora=pasado.strftime("%H:%M"))
        self.assertTrue(r["reply"].startswith("Eso es de Pedido de pienso."), r["reply"])
        self.assertEqual(r["agent_state"]["ModelParms"]["Reminder"]["Hora"], "")
        r = turn(self.brain, None, "Quiero realizar un pedido.", "REM_WAITING_REQUEST")
        self.assertTrue(r["reply"].startswith("Eso es de Pedido de pienso."), r["reply"])

    def test_reminder_about_an_order_is_still_ours(self):
        manana = (now_spain() + timedelta(days=1)).strftime("%d-%m-%Y")
        r = turn(self.brain, None, "recuérdame hacer un pedido de pienso mañana a las diez", "REM_CAPTURE",
                 fecha=manana, hora="10:00", texto="Hacer un pedido de pienso")
        self.assertEqual(estado(r), "REM_CONFIRM")

    def test_in_30_seconds_moves_to_a_safe_minute(self):
        # El LLM puede dar el minuto actual o el siguiente: los dos acaban en un minuto seguro.
        for segundos in (0, 40):
            pronto = now_spain() + timedelta(seconds=segundos)
            r = turn(self.brain, None, "alarma en 30 segundos", "REM_CAPTURE",
                     fecha=pronto.strftime("%d-%m-%Y"), hora=pronto.strftime("%H:%M"))
            self.assertEqual(estado(r), "REM_CONFIRM", segundos)
            rem = r["agent_state"]["ModelParms"]["Reminder"]
            cuando = datetime.strptime(rem["Fecha"] + " " + rem["Hora"], "%d-%m-%Y %H:%M")
            self.assertGreaterEqual((cuando - now_spain()).total_seconds(), 120, segundos)


if __name__ == "__main__":
    unittest.main()
