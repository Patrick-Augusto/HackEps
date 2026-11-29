import unittest
from datetime import timedelta

from Recordatorios.ReminderAgent import ReminderAgent, now_spain
from tests.test_reminder import FakeReminderBrain, estado, turn


class FlakyCreateBrain(FakeReminderBrain):
    """create_reminder fails once, then works."""

    def __init__(self):
        super().__init__()
        self.failures = 1

    def create_reminder(self, text, scheduled_at, tone="tono1", metadata=None):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("brain down")
        return super().create_reminder(text, scheduled_at, tone, metadata)


def boom(*args, **kwargs):
    raise RuntimeError("down")


def run_agent(api, user_text, estado_llm, reminder=None):
    agent = ReminderAgent({"user_text": user_text, "previous_state": None}, api)
    agent.set_llm_response({"ModelName": "Recordatorios",
                            "ModelParms": {"Estado": estado_llm, "Reminder": reminder or {}}})
    agent.validateResponse()
    return agent


class ReminderMinorTest(unittest.TestCase):
    def setUp(self):
        self.fecha = (now_spain() + timedelta(days=1)).strftime("%d-%m-%Y")

    def test_single_yes_after_failed_create_retries(self):
        brain = FlakyCreateBrain()
        state = turn(brain, None, "avisame", "REM_CAPTURE", fecha=self.fecha, hora="10:00", texto="Silo")["agent_state"]
        r = turn(brain, state, "si", "REM_CREATE", fecha=self.fecha, hora="10:00", texto="Silo")
        self.assertIn("otra vez", r["reply"])
        self.assertEqual(brain.created, [])
        r = turn(brain, r["agent_state"], "sí", "REM_CREATE", fecha=self.fecha, hora="10:00", texto="Silo")
        self.assertEqual(len(brain.created), 1)
        self.assertTrue(r["delete_conversation"])

    def test_llm_down_keeps_state_and_asks_again(self):
        brain = FakeReminderBrain()
        state = turn(brain, None, "avisame", "REM_CAPTURE", fecha=self.fecha, hora="10:00", texto="Silo")["agent_state"]
        agent = ReminderAgent({"user_text": "cambialo a las cinco", "previous_state": state}, brain)
        agent.set_llm_response({})  # serve.py's fallback when the LLM call fails
        agent.validateResponse()
        self.assertEqual(agent.chatGPTResponse["ModelParms"], state["ModelParms"])
        self.assertIn("No te he entendido", agent.chatGPTResponse["Message_text"])

    def test_salir_with_a_task_is_not_exit(self):
        r = turn(FakeReminderBrain(), None, "salir a correr mañana a las 7", "REM_CAPTURE",
                 fecha=self.fecha, hora="07:00", texto="salir a correr")
        self.assertFalse(r["delete_conversation"])
        self.assertEqual(estado(r), "REM_CONFIRM")

    def test_exit_phrases(self):
        for text in ("salir", "Salir.", "salir del recordatorio", "salir de recordatorios", "salir ya", "salir por favor", "salir, gracias"):
            r = turn(FakeReminderBrain(), None, text, "REM_CAPTURE")
            self.assertTrue(r["delete_conversation"], text)

    def test_list_failure_keeps_state(self):
        api = dict(FakeReminderBrain().api(), list_reminders=boom)
        agent = run_agent(api, "mis recordatorios", "REM_INFO_LIST")
        agent.processResponse()
        r = agent.build_result()
        self.assertIn("No he podido consultar", r["reply"])
        self.assertEqual(estado(r), "REM_WAITING_REQUEST")
        self.assertEqual(r["agent_state"]["ModelParms"]["Lista"], [])
        self.assertFalse(r["delete_conversation"])

    def test_cancel_failure(self):
        api = dict(FakeReminderBrain().api(), cancel_reminder=boom)
        agent = run_agent(api, "cancela 1", "REM_CANCEL", {"ReminderId": "r1"})
        agent.processResponse()
        r = agent.build_result()
        self.assertIn("No he podido cancelarlo", r["reply"])
        self.assertEqual(estado(r), "REM_WAITING_REQUEST")
        self.assertFalse(r["delete_conversation"])

    def test_validado_si_with_past_date_goes_back_to_capture(self):
        brain = FakeReminderBrain()
        past = (now_spain() - timedelta(days=1)).strftime("%d-%m-%Y")
        agent = run_agent(brain.api(), "x", "REM_CREATE")
        parms = agent.chatGPTResponse["ModelParms"]
        parms.update(Estado="REM_CREATE", Validado="Si", Reminder=dict(parms["Reminder"], Fecha=past, Hora="10:00"))
        agent.processResponse()
        parms = agent.chatGPTResponse["ModelParms"]
        self.assertEqual((parms["Estado"], parms["Validado"]), ("REM_CAPTURE", "No"))
        self.assertTrue(agent.chatGPTResponse["Message_text"])
        self.assertEqual(brain.created, [])


if __name__ == "__main__":
    unittest.main()
