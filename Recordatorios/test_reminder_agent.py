"""Self-check for ReminderAgent without Brain or the LLM.

Run: python Recordatorios/test_reminder_agent.py
"""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Recordatorios.ReminderAgent import ReminderAgent, now_spain  # noqa: E402


class FakeBrain:
    def __init__(self):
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
        self.created.append((text, scheduled_at, tone))
        return {"reminder": {"reminder_id": f"new{len(self.created)}", "text": text, "scheduled_at": scheduled_at}}

    def cancel_reminder(self, reminder_id):
        self.cancelled.append(reminder_id)
        return {"updated": True, "reminder": {"reminder_id": reminder_id}}


def turn(brain, state, user_text, estado, fecha="", hora="", texto="", tono="tono1", reminder_id=""):
    """One request cycle, with `estado`/fields standing in for the LLM output."""
    agent = ReminderAgent({"user_text": user_text, "previous_state": state}, brain.api())
    agent.set_llm_response({
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": estado,
            "Validado": "Si",  # the LLM lying must not matter
            "Reminder": {"ReminderId": reminder_id, "Texto": texto, "Fecha": fecha, "Hora": hora, "Tono": tono},
            "Lista": (state or {}).get("ModelParms", {}).get("Lista", []),
        },
        "Message_text": "llm",
        "Message_voice": "llm",
    })
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


def demo():
    future = now_spain() + timedelta(days=1)
    fecha, hora = future.strftime("%d-%m-%Y"), "10:00"
    past = now_spain() - timedelta(days=1)

    # Missing hour -> capture, nothing created.
    brain = FakeBrain()
    r = turn(brain, None, "recuerdame mañana", "REM_CREATE", fecha=fecha)
    assert r["agent_state"]["ModelParms"]["Estado"] == "REM_CAPTURE", r
    assert "hora" in r["reply"].lower() and not brain.created

    # Invalid formats and past instants are rejected.
    for bad in ({"fecha": "32-13-2027", "hora": "10:00"}, {"fecha": fecha, "hora": "25:61"},
                {"fecha": past.strftime("%d-%m-%Y"), "hora": "10:00"}):
        r = turn(brain, None, "x", "REM_CREATE", **bad)
        assert r["agent_state"]["ModelParms"]["Estado"] == "REM_CAPTURE", (bad, r)
    assert not brain.created

    # Alarm without text: summary first, LLM's CREATE ignored until confirmed.
    r = turn(brain, None, "avisame mañana a las 10", "REM_CREATE", fecha=fecha, hora=hora, tono="tono9")
    state = r["agent_state"]
    assert state["ModelParms"]["Estado"] == "REM_CONFIRM" and not brain.created, r
    assert state["ModelParms"]["Reminder"]["Tono"] == "tono1"  # invalid tone -> tono1
    assert "¿Lo creo?" in r["reply"]

    # Changing a field while confirming -> new summary, still not created.
    r = turn(brain, state, "mejor a las 11", "REM_CREATE", fecha=fecha, hora="11:00", tono="tono dos")
    state = r["agent_state"]
    assert state["ModelParms"]["Estado"] == "REM_CONFIRM" and not brain.created, r
    assert state["ModelParms"]["Reminder"]["Tono"] == "tono2"

    # Confirm -> created with normalized scheduled_at, conversation closed.
    r = turn(brain, state, "si", "REM_CREATE", fecha=fecha, hora="11:00", tono="tono2")
    assert brain.created == [("", future.strftime("%Y-%m-%d") + " 11:00", "tono2")], brain.created
    assert r["delete_conversation"] is True

    # "no" to the summary -> asks what to change, no creation.
    brain = FakeBrain()
    r = turn(brain, None, "x", "REM_CAPTURE", fecha=fecha, hora=hora, texto="Silo 2")
    r = turn(brain, r["agent_state"], "no", "REM_CAPTURE", fecha=fecha, hora=hora, texto="Silo 2")
    assert r["agent_state"]["ModelParms"]["Estado"] == "REM_CAPTURE" and not brain.created
    assert "cambiar" in r["reply"]

    # Exit at any point, even if the LLM misses it.
    r = turn(brain, r["agent_state"], "Salir.", "REM_CAPTURE", fecha=fecha, hora=hora)
    assert r["delete_conversation"] is True and not brain.created

    # List, then cancel only an id that is in the active list.
    brain = FakeBrain()
    r = turn(brain, None, "que recordatorios tengo", "REM_INFO_LIST")
    assert "1." in r["reply"] and len(r["agent_state"]["ModelParms"]["Lista"]) == 2
    r2 = turn(brain, r["agent_state"], "cancela el 9", "REM_CANCEL", reminder_id="inventado")
    assert not brain.cancelled and "¿Cuál cancelo?" in r2["reply"]
    r3 = turn(brain, r["agent_state"], "cancela el 2", "REM_CANCEL", reminder_id="r2")
    assert brain.cancelled == ["r2"] and "Cancelado" in r3["reply"]

    print("ReminderAgent self-check OK")


if __name__ == "__main__":
    demo()
