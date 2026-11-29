import copy
import re
import unicodedata
from datetime import datetime, timedelta

from asr import es_ruido


DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%y", "%d/%m/%y")
TIME_FORMATS = ("%H:%M", "%H:%M:%S", "%H.%M", "%Hh%M", "%H")
EXIT_WORDS = {
    "salir", "sal", "salte", "terminar", "termina", "terminado", "fin", "adios",
    "cancelar", "cancela", "cerrar", "cierra", "exit", "nada", "nada mas", "ya esta",
}
YES_WORDS = {"si", "si confirmo", "confirmo", "confirma", "vale", "adelante", "ok", "de acuerdo",
             "si adelante", "correcto", "crealo", "si crealo", "perfecto"}
NO_WORDS = {"no", "no gracias", "espera"}
TONE_WORDS = {"1": "tono1", "uno": "tono1", "2": "tono2", "dos": "tono2", "3": "tono3", "tres": "tono3"}
MAX_TEXT_LENGTH = 120
LIST_LIMIT = 5


def now_spain():
    """Spanish wall-clock time. SDD §7.2: the demo laptop runs in Europe/Madrid, and this is the
    same clock app.py injects into the prompt, so there is exactly one notion of "now"."""
    return datetime.now()


# Preguntas del otro agente (granjas, pienso, pedidos) que llegan aquí; "recuérdame hacer un pedido" sí es nuestro.
OTRO_AGENTE = re.compile(r"\b(granja|granjas|pienso|silo|silos|lote|lotes|pedido|pedidos|cerdos|animales)\b")
PROPIO = re.compile(r"recuerd|recordatorio|alarma|avisa|despierta|aviso")
MARGEN_S = 120  # el reloj trabaja por minutos: "en 30 segundos" ya habría pasado al confirmar


def plain_text(value):
    """Lowercase, no accents, no punctuation: for keyword matching only."""
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def parse_with(value, formats):
    value = str(value or "").strip()
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def format_when(moment):
    return moment.strftime("%d/%m/%Y %H:%M")


class ReminderAgent:
    AGENT_NAME = "Recordatorios"
    EXIT_STATES = {"REM_EXIT"}
    INFO_STATES = {"REM_INFO_LIST"}
    VALID_STATES = {
        "REM_WAITING_REQUEST",
        "REM_CAPTURE",
        "REM_CONFIRM",
        "REM_CREATE",
        "REM_INFO_LIST",
        "REM_CANCEL",
        "REM_EXIT",
    }
    VALID_TONES = {"tono1", "tono2", "tono3"}

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = self.prevState
        self.delete_conversation_requested = False

    def end_conversation(self):
        """Solicita a Brain que elimine el contexto al terminar esta respuesta."""
        self.delete_conversation_requested = True

    def build_default_reminder(self):
        return {
            "ReminderId": "",
            "Texto": "",
            "Fecha": "",
            "Hora": "",
            "Tono": "tono1",
        }

    def build_default_state(self):
        return {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {
                "Estado": "REM_WAITING_REQUEST",
                "Validado": "No",
                "Reminder": self.build_default_reminder(),
            },
            "Message_text": "Hola. Dime que recordatorio quieres crear o consultar.",
            "Message_voice": "Hola. Dime que recordatorio quieres crear o consultar.",
        }

    def load_previous_state(self):
        previous_state = self.payload.get("previous_state")
        if not isinstance(previous_state, dict):
            return self.build_default_state()

        if str(previous_state.get("ModelName") or "").strip() != self.AGENT_NAME:
            return self.build_default_state()

        return previous_state

    def set_llm_response(self, llm_response):
        self.chatGPTResponse = llm_response

    # ------------------------------------------------------------------ helpers

    def log(self, message, *args):
        if self.logger:
            self.logger.info("[Recordatorios] " + message, *args)

    def previous_parms(self):
        parms = self.prevState.get("ModelParms")
        return parms if isinstance(parms, dict) else {}

    def normalize_tone(self, tone):
        tone = plain_text(tone).replace(" ", "")
        if tone in self.VALID_TONES:
            return tone
        return TONE_WORDS.get(tone.replace("tono", ""), "tono1")

    def normalize_reminder(self, reminder):
        reminder = reminder if isinstance(reminder, dict) else {}
        return {
            "ReminderId": str(reminder.get("ReminderId") or "").strip(),
            "Texto": str(reminder.get("Texto") or "").strip()[:MAX_TEXT_LENGTH],
            "Fecha": str(reminder.get("Fecha") or "").strip(),
            "Hora": str(reminder.get("Hora") or "").strip(),
            "Tono": self.normalize_tone(reminder.get("Tono")),
        }

    def is_exit_request(self):
        text = plain_text(self.userMessageText)
        # "salir a correr mañana" is a reminder, not an exit.
        return text in EXIT_WORDS or bool(re.match(r"salir\s+(del?|ya|ahora|por favor|gracias)\b", text))

    def summary(self, reminder, moment):
        """One fact per line for the watch screen, ending in what to say."""
        what = f'"{reminder["Texto"]}"' if reminder["Texto"] else "Alarma sin texto"
        tone = "Tono " + reminder["Tono"].replace("tono", "")
        return f"{what}\n{moment.strftime('%d/%m/%Y')}, {moment.strftime('%H:%M')}\n{tone}\n¿Lo creo? Di sí o no"

    # ---------------------------------------------------------------- contract

    def validateResponse(self):
        if es_ruido(self.userMessageText):
            # Silencio o alucinación del reconocimiento de voz: la conversación se queda donde estaba.
            self.chatGPTResponse = copy.deepcopy(self.prevState)
            confirming = self.previous_parms().get("Estado") == "REM_CONFIRM"
            self.set_message("No te he oído bien. ¿Lo creo? Di sí o no." if confirming else "No te he oído bien. Repítelo, por favor.",
                             "No te he oído bien. Repítelo.")
            return
        llm = self.chatGPTResponse if isinstance(self.chatGPTResponse, dict) else {}
        llm_parms = llm.get("ModelParms") if isinstance(llm.get("ModelParms"), dict) else {}
        prev_parms = self.previous_parms()
        if not llm.get("ModelParms") and not self.is_exit_request() \
                and plain_text(self.userMessageText) not in YES_WORDS | NO_WORDS:
            # No usable LLM output (e.g. serve.py's fallback when the LLM is down): keep the state, ask again.
            self.chatGPTResponse = copy.deepcopy(self.prevState)
            self.set_message("No te he entendido. ¿Puedes repetirlo?", "No te he entendido. Repítelo.")
            return

        proposed = str(llm_parms.get("Estado") or "").strip().upper()
        if proposed not in self.VALID_STATES:
            proposed = "REM_CAPTURE" if llm_parms.get("Reminder") else "REM_WAITING_REQUEST"

        reminder = self.normalize_reminder(llm_parms.get("Reminder", prev_parms.get("Reminder")))
        lista = prev_parms.get("Lista") if isinstance(prev_parms.get("Lista"), list) else []

        # Rebuild the state from scratch: only our normalized fields survive.
        self.chatGPTResponse = {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {"Estado": proposed, "Validado": "No", "Reminder": reminder, "Lista": lista},
            "Message_text": str(llm.get("Message_text") or "").strip(),
            "Message_voice": str(llm.get("Message_voice") or "").strip(),
        }
        parms = self.chatGPTResponse["ModelParms"]

        if self.is_exit_request() or proposed == "REM_EXIT":
            parms["Estado"] = "REM_EXIT"
            self.set_message("Saliendo de recordatorios.", "Hasta luego.")
            return

        said = plain_text(self.userMessageText)
        if OTRO_AGENTE.search(said) and not PROPIO.search(said) and proposed not in ("REM_INFO_LIST", "REM_CANCEL"):
            # Caso real 29/11 10:16: preguntas de granjas aquí acababan validando un recordatorio viejo.
            parms["Reminder"] = self.normalize_reminder(prev_parms.get("Reminder"))
            parms["Estado"] = prev_parms.get("Estado") if prev_parms.get("Estado") in self.VALID_STATES else "REM_WAITING_REQUEST"
            parms["Validado"] = prev_parms.get("Validado") or "No"
            self._descartar_si_paso(parms)
            self.set_message("Eso es de Pedido de pienso. Di «salir» y elige Pedido de pienso.",
                             "Eso es de pedido de pienso. Di salir.")
            return

        if proposed in ("REM_INFO_LIST", "REM_CANCEL"):
            # Listing/cancelling must not touch the reminder being captured; only the target id comes from the LLM.
            parms["Reminder"] = dict(self.normalize_reminder(prev_parms.get("Reminder")), ReminderId=reminder["ReminderId"])
            return  # resolved against Brain in processResponse

        # SDD §5.4: the confirmed snapshot IS prevState. On "sí" we create what the user saw,
        # not the LLM's re-emission (it may drift); new data in the message means a new summary.
        prev_reminder = self.normalize_reminder(prev_parms.get("Reminder"))
        viejo = self._momento(prev_reminder)
        if viejo is not None and viejo <= now_spain() and \
                (reminder["Fecha"], reminder["Hora"]) == (prev_reminder["Fecha"], prev_reminder["Hora"]):
            # La hora del recordatorio en curso ya pasó y el usuario no dio otra: se descarta una vez,
            # en vez de repetir "ya ha pasado" a cada frase (caso real 29/11 10:15-10:18).
            parms["Reminder"] = self.normalize_reminder({})
            parms["Estado"] = "REM_WAITING_REQUEST"
            self.set_message("El recordatorio de las {} ya pasó y lo he descartado. ¿Qué quieres hacer?".format(
                viejo.strftime("%H:%M")), "Ese recordatorio ya pasó. ¿Qué quieres hacer?")
            return
        confirming = prev_parms.get("Estado") == "REM_CONFIRM" and prev_parms.get("Validado") == "Si"
        if confirming:
            said = plain_text(self.userMessageText)
            unchanged = self.same_reminder(reminder, prev_reminder)
            if said in YES_WORDS or (proposed == "REM_CREATE" and unchanged):
                parms["Reminder"] = prev_reminder
                snapshot = self.validateReminder(prev_reminder)
                if snapshot["ok"]:
                    parms["Estado"] = "REM_CREATE"
                    parms["Validado"] = "Si"
                else:  # e.g. the time passed while the user was deciding
                    parms["Estado"] = "REM_CAPTURE"
                    self.set_message(snapshot["error"], snapshot["voice"])
                return
            if said in NO_WORDS or (proposed == "REM_CAPTURE" and unchanged):
                parms["Reminder"] = prev_reminder
                parms["Estado"] = "REM_CAPTURE"
                self.set_message("Vale. ¿Qué quieres cambiar? Fecha, hora, texto o tono.", "¿Qué quieres cambiar?")
                return

        momento = self._momento(reminder)
        ahora = now_spain()
        if momento is not None and ahora - timedelta(seconds=60) < momento < ahora + timedelta(seconds=MARGEN_S):
            # "En 30 segundos": el reloj avisa por minutos y hay que confirmar; se mueve al primer minuto seguro.
            seguro = (ahora + timedelta(seconds=MARGEN_S)).replace(second=0, microsecond=0) + timedelta(minutes=1)
            reminder["Fecha"], reminder["Hora"] = seguro.strftime("%d-%m-%Y"), seguro.strftime("%H:%M")
            parms["Reminder"] = reminder
        validation = self.validateReminder(reminder)
        has_data = bool(reminder["Fecha"] or reminder["Hora"] or reminder["Texto"])

        if not validation["ok"]:
            parms["Estado"] = "REM_CAPTURE" if has_data else "REM_WAITING_REQUEST"
            if has_data or not self.chatGPTResponse["Message_text"]:
                self.set_message(validation["error"], validation["voice"])
            return

        parms["Estado"] = "REM_CONFIRM"
        parms["Validado"] = "Si"
        self.set_message(self.summary(reminder, validation["moment"]), "¿Lo creo? Di sí o no.")

    def _momento(self, reminder):
        """Instante del recordatorio o None si falta o no se entiende la fecha/hora."""
        day = parse_with(reminder.get("Fecha"), DATE_FORMATS) if reminder.get("Fecha") else None
        clock = parse_with(reminder.get("Hora"), TIME_FORMATS) if reminder.get("Hora") else None
        if day is None or clock is None:
            return None
        return day.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)

    def _descartar_si_paso(self, parms):
        momento = self._momento(parms["Reminder"])
        if momento is not None and momento <= now_spain():
            parms["Reminder"] = self.normalize_reminder({})
            parms["Estado"], parms["Validado"] = "REM_WAITING_REQUEST", "No"

    def same_reminder(self, a, b):
        """Same instant/text/tone, tolerant to format drift ("9:00" vs "09:00")."""
        return (
            a["Texto"] == b["Texto"]
            and a["Tono"] == b["Tono"]
            and self.validateReminder(a)["scheduled_at"] == self.validateReminder(b)["scheduled_at"]
        )

    def validateReminder(self, reminder):
        """Returns {"ok", "scheduled_at", "moment", "error", "voice"}."""
        def fail(error, voice=None):
            return {"ok": False, "scheduled_at": "", "moment": None, "error": error, "voice": voice or error}

        if not reminder["Fecha"] and not reminder["Hora"]:
            return fail("¿Para qué día y hora?", "¿Para qué día y a qué hora?")
        if not reminder["Fecha"]:
            return fail("¿Qué día? Ej: 20-08-2027.", "¿Qué día?")
        if not reminder["Hora"]:
            return fail("¿A qué hora? Ej: 10:00.", "¿A qué hora?")

        day = parse_with(reminder["Fecha"], DATE_FORMATS)
        if day is None:
            return fail(f"Fecha no válida: {reminder['Fecha']}. Usa día-mes-año.", "La fecha no es válida.")
        clock = parse_with(reminder["Hora"], TIME_FORMATS)
        if clock is None:
            return fail(f"Hora no válida: {reminder['Hora']}. Usa HH:MM.", "La hora no es válida.")

        moment = day.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
        if moment <= now_spain():
            return fail(f"{format_when(moment)} ya ha pasado. Dime una fecha futura.", "Esa hora ya ha pasado.")

        return {
            "ok": True,
            "scheduled_at": moment.strftime("%Y-%m-%d %H:%M"),
            "moment": moment,
            "error": "",
            "voice": "",
        }

    def processResponse(self):
        if es_ruido(self.userMessageText):
            return  # validateResponse ya pidió repetir; nada que ejecutar
        parms = self.chatGPTResponse["ModelParms"]
        estado = parms["Estado"]

        if estado in self.EXIT_STATES:
            self.end_conversation()
        elif estado in self.INFO_STATES:
            self.handle_info_state()
        elif estado == "REM_CANCEL":
            self.handle_cancel_state()
        elif estado == "REM_CREATE":
            self.handle_create_state()

    # ------------------------------------------------------------------ actions

    def handle_create_state(self):
        parms = self.chatGPTResponse["ModelParms"]
        reminder = parms["Reminder"]
        # Re-validate right before acting: time keeps moving between turns.
        validation = self.validateReminder(reminder)
        if parms.get("Validado") != "Si" or not validation["ok"]:
            parms["Estado"] = "REM_CAPTURE"
            parms["Validado"] = "No"
            self.set_message(validation["error"] or "Revisemos el recordatorio.", validation["voice"] or None)
            return

        try:
            # A resent "sí" (watch timeout) or a retry after an ambiguous Brain answer must not ring twice.
            created = self.find_same_active(reminder, validation["scheduled_at"]) \
                or self.createReminder(reminder, validation["scheduled_at"])
        except Exception:
            if self.logger:
                self.logger.exception("[Recordatorios] create_reminder fallo")
            parms["Estado"] = "REM_CONFIRM"
            parms["Validado"] = "Si"  # keep the confirmed snapshot: one "sí" retries
            self.set_message("No he podido crearlo. ¿Lo intento otra vez?", "No he podido crearlo.")
            return

        reminder["ReminderId"] = str(created["reminder_id"])
        self.set_message(f"Creado para el {format_when(validation['moment'])}.", "Recordatorio creado.")
        if self.should_end_conversation_after_create(created):
            self.end_conversation()

    def createReminder(self, reminder, scheduled_at):
        result = self.brain_api["create_reminder"](
            text=reminder["Texto"],
            scheduled_at=scheduled_at,
            tone=reminder["Tono"],
        )
        created = (result or {}).get("reminder")
        if not isinstance(created, dict) or created.get("reminder_id") is None:
            raise ValueError(f"Respuesta inesperada de create_reminder: {result}")
        self.log("creado %s para %s", created.get("reminder_id"), scheduled_at)
        return created

    def find_same_active(self, reminder, scheduled_at):
        """Active reminder with the same minute and text, or None. A failed lookup never blocks creating."""
        try:
            result = self.brain_api["list_reminders"](include_closed=False, limit=50)
        except Exception:
            if self.logger:
                self.logger.exception("[Recordatorios] list_reminders fallo antes de crear")
            return None
        minute = str(scheduled_at).replace("T", " ")[:16]
        for item in (result or {}).get("reminders") or []:
            if (isinstance(item, dict) and item.get("reminder_id") is not None
                    and str(item.get("scheduled_at") or "").replace("T", " ")[:16] == minute
                    and str(item.get("text") or "") == reminder["Texto"]):
                self.log("ya existe %s para %s, no se duplica", item["reminder_id"], scheduled_at)
                return item
        return None

    def fetch_active_reminders(self):
        result = self.brain_api["list_reminders"](include_closed=False, limit=LIST_LIMIT)
        reminders = (result or {}).get("reminders") or []
        lista = []
        for item in reminders[:LIST_LIMIT]:
            when = parse_with(str(item.get("scheduled_at") or "").replace("T", " ")[:16], ("%Y-%m-%d %H:%M",))
            lista.append({
                "ReminderId": str(item.get("reminder_id") or ""),
                "Texto": str(item.get("text") or ""),
                "Cuando": format_when(when) if when else str(item.get("scheduled_at") or ""),
            })
        return lista

    def render_list(self, lista):
        lines = [f"{i}. {r['Cuando']} {r['Texto'] or 'Alarma'}" for i, r in enumerate(lista, 1)]
        return "\n".join(lines)

    def handle_info_state(self):
        parms = self.chatGPTResponse["ModelParms"]
        parms["Validado"] = "No"
        parms["Estado"] = "REM_WAITING_REQUEST"
        try:
            lista = self.fetch_active_reminders()
        except Exception:
            if self.logger:
                self.logger.exception("[Recordatorios] list_reminders fallo")
            self.set_message("No he podido consultar tus recordatorios.")
            return

        parms["Lista"] = lista
        if not lista:
            self.set_message("No tienes recordatorios activos.")
            return
        self.set_message(
            self.render_list(lista) + "\nPuedes cancelar uno por su número.",
            f"Tienes {len(lista)} recordatorios activos.",
        )

    def handle_cancel_state(self):
        parms = self.chatGPTResponse["ModelParms"]
        parms["Validado"] = "No"
        parms["Estado"] = "REM_WAITING_REQUEST"
        reminder_id = parms["Reminder"]["ReminderId"]
        parms["Reminder"]["ReminderId"] = ""

        try:
            lista = self.fetch_active_reminders()
        except Exception:
            if self.logger:
                self.logger.exception("[Recordatorios] list_reminders fallo")
            self.set_message("No he podido consultar tus recordatorios.")
            return
        parms["Lista"] = lista

        target = next((r for r in lista if r["ReminderId"] and r["ReminderId"] == reminder_id), None)
        if target is None:
            # Never cancel an id we did not just see in the active list.
            if not lista:
                self.set_message("No tienes recordatorios activos.")
            else:
                self.set_message(self.render_list(lista) + "\n¿Cuál cancelo? Di el número.", "¿Cuál cancelo?")
            return

        try:
            result = self.brain_api["cancel_reminder"](target["ReminderId"])
        except Exception:
            if self.logger:
                self.logger.exception("[Recordatorios] cancel_reminder fallo")
            self.set_message("No he podido cancelarlo. Inténtalo de nuevo.")
            return

        if not (result or {}).get("updated"):
            self.set_message("No se ha podido cancelar ese recordatorio.")
            return
        parms["Lista"] = [r for r in lista if r is not target]
        self.set_message(f"Cancelado: {target['Cuando']} {target['Texto'] or 'Alarma'}.", "Recordatorio cancelado.")

    def should_end_conversation_after_create(self, created_result):
        return True

    def set_message(self, text, voice_text=None):
        message_text = (text or "").strip() or "Indicame que necesitas."
        message_voice = (voice_text or message_text).strip() or message_text
        self.chatGPTResponse["Message_text"] = message_text
        self.chatGPTResponse["Message_voice"] = message_voice

    def build_result(self):
        reply = (self.chatGPTResponse.get("Message_text") or "").strip()
        voice_reply = (self.chatGPTResponse.get("Message_voice") or reply).strip() or reply
        return {
            "reply": reply,
            "voice_reply": voice_reply,
            "delete_conversation": self.delete_conversation_requested,
            "agent_state": self.chatGPTResponse,
        }
