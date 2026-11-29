import copy
import math
import re

import insights
from asr import es_ruido
from PedidoPienso.pp_matching import norm, resolve
from PedidoPienso.pp_rules import (
    KILOS_MAX_PEDIDO, KILOS_MIN_PEDIDO, default_pedido, dias_txt, flatten_lines, fmt_kg, resumen, validate_pedido,
)

# Respuestas cortas que deciden el flujo sin depender del LLM.
EXIT_WORDS = {"salir", "sal", "cancelar", "cancela", "terminar", "termina", "adios", "fin", "salir del agente"}
YES_WORDS = {"si", "si confirmo", "confirmo", "confirma", "vale", "adelante", "ok", "de acuerdo", "si adelante", "correcto"}
NO_WORDS = {"no", "no gracias", "espera"}
# "Hazlo tú": aceptan la propuesta del agente aunque no la haya ofrecido aún ("pide lo que falta").
ACCEPT_HINTS = ("lo que falta", "lo que haga falta", "sugier", "propon", "propuesta", "aprob", "aprueb",
                "preparal", "hazlo", "recomiend", "lo que digas", "lo que veas")
YES_FIRST = {"si", "vale", "ok", "venga", "perfecto", "dale", "adelante", "claro"}
QUESTION_FIRST = {"que", "cual", "cuanto", "cuantos", "cuanta", "como", "donde", "cuando"}
# Confirmar crea un pedido real: solo un "sí" claro, nunca "me va bien" aunque el LLM lo lea como PP_CREATE.
CONFIRM_FIRST = YES_FIRST | {"confirmo", "confirma", "correcto"}
# Peticiones de otro agente: se reconoce sin el LLM.
OTRO_AGENTE = re.compile(r"\b(recuerdame|recordatorio|recordar|alarma|avisame|despiertame|temporizador)\b")
MENOS = re.compile(r"(?<!\bno )(?<!\bal )\bmenos (de )?\d")  # "no menos de 6000" / "al menos 6000" no son negativos


def _es_si(texto):
    palabras = texto.split()
    return bool(palabras) and palabras[0] in CONFIRM_FIRST and "no" not in palabras


def _esencia(pedidos):
    """Lo que el usuario ve del pedido: granja y (pienso, kilos, silo). Para saber si una frase lo cambió."""
    return sorted((p.get("Granja"), l.get("Pienso"), lp.get("Kilos"), lp.get("Silo"))
                  for p in pedidos for l in p.get("Lineas") or [] for lp in l.get("LineasPienso") or [])


def _acepta(original, ofrecida):
    """Un "sí" solo acepta si el turno anterior ofreció una propuesta. Nunca acepta una pregunta
    ("¿qué me sugieres?") ni un "sí" con datos propios ("sí, 6000 en el silo 2": manda lo que dijo)."""
    texto = norm(original)
    palabras = texto.split()
    if not palabras or palabras[0] == "no" or "?" in original or palabras[0] in QUESTION_FIRST:
        return False
    if any(h in texto for h in ACCEPT_HINTS):
        return True
    return ofrecida and palabras[0] in YES_FIRST and not any(c.isdigit() for c in texto)


def _cinco(items, sep=", "):
    """Pantalla pequeña: como mucho 5 elementos por mensaje (SDD S13)."""
    extra = "{}(+{} más)".format(sep, len(items) - 5) if len(items) > 5 else ""
    return sep.join(items[:5]) + extra


class PedidoPiensoAgent:
    AGENT_NAME = "PedidoPienso"
    EXIT_STATES = {"PP_EXIT"}
    INFO_STATES = {
        "PP_INFO_FARMS",
        "PP_INFO_SILOS",
        "PP_INFO_PROGRAM",
        "PP_INFO_PEDIDO",
        "PP_INFO_LIMITES",
        "PP_INFO_LOTE",
        "PP_INFO_HISTORIAL",
        "PP_OTRO_AGENTE",
    }
    VALID_STATES = {
        "PP_WAITING_REQUEST",
        "PP_CAPTURE",
        "PP_CONFIRM",
        "PP_CREATE",
        "PP_INFO_FARMS",
        "PP_INFO_SILOS",
        "PP_INFO_PROGRAM",
        "PP_INFO_PEDIDO",
        "PP_INFO_LIMITES",
        "PP_INFO_LOTE",
        "PP_INFO_HISTORIAL",
        "PP_OTRO_AGENTE",
        "PP_EXIT",
    }

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = self.prevState
        self.delete_conversation_requested = False

    def run(self):
        raise NotImplementedError("app.py debe orquestar el flujo del agente.")

    def end_conversation(self):
        """Solicita a Brain que elimine el contexto al terminar esta respuesta."""
        self.delete_conversation_requested = True

    def build_default_pedido(self):
        return default_pedido()

    def build_default_state(self):
        return {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {
                "Pedido": [],
                "Estado": "PP_WAITING_REQUEST",
                "Validado": "No",
            },
            "Message_text": "Hola. Indicame que quieres hacer con el pedido de pienso.",
            "Message_voice": "Hola. Indicame que quieres hacer con el pedido de pienso.",
        }

    def load_previous_state(self):
        previous_state = self.payload.get("previous_state")
        if not isinstance(previous_state, dict):
            return self.build_default_state()

        if str(previous_state.get("ModelName") or "").strip() != self.AGENT_NAME:
            return self.build_default_state()

        if not isinstance(previous_state.get("ModelParms"), dict):
            return self.build_default_state()

        return previous_state

    def set_llm_response(self, llm_response):
        self.chatGPTResponse = llm_response

    # ------------------------------------------------------------------ helpers

    def _log_error(self, where):
        if self.logger:
            self.logger.exception("PedidoPienso: error en %s", where)

    def _set_state(self, estado, validado="No"):
        parms = self.chatGPTResponse["ModelParms"]
        parms["Estado"] = estado
        parms["Validado"] = validado

    def _prev_parms(self):
        parms = self.prevState.get("ModelParms")
        return parms if isinstance(parms, dict) else {}

    def _normalize_pedidos(self, pedidos):
        """Estructura del contrato, rellenando lo que falte. Acepta lineas planas del LLM."""
        if isinstance(pedidos, dict):
            pedidos = [pedidos]
        if not isinstance(pedidos, list):
            return []
        out = []
        for p in pedidos:
            if not isinstance(p, dict):
                continue
            pedido = default_pedido()
            for key in ("Granja", "FechaPedido", "LoteGranja", "Observaciones"):
                valor = p.get(key)
                pedido[key] = "" if valor is None else str(valor).strip()
            for linea in p.get("Lineas") or []:
                if not isinstance(linea, dict):
                    continue
                partes = linea.get("LineasPienso")
                if not isinstance(partes, list):
                    partes = [{"Kilos": linea.get("Kilos", ""), "Silo": linea.get("Silo", "")}]
                partes = [
                    {"Kilos": "" if lp.get("Kilos") is None else str(lp.get("Kilos")).strip(),
                     "Silo": "" if lp.get("Silo") is None else str(lp.get("Silo")).strip()}
                    for lp in partes if isinstance(lp, dict)
                ]
                partes = [lp for lp in partes if lp["Kilos"] or lp["Silo"]]
                pienso = str(linea.get("Pienso") or "").strip()
                if pienso or partes:
                    pedido["Lineas"].append({"Pienso": pienso, "LineasPienso": partes})
            if pedido["Granja"] or pedido["Lineas"] or pedido["LoteGranja"]:
                out.append(pedido)
        return out

    # ------------------------------------------------------------------ flujo

    def validateResponse(self):
        try:
            self._validate_response()
        except Exception:
            self._log_error("validateResponse")
            self.chatGPTResponse = copy.deepcopy(self.prevState)
            self._set_state(self._prev_parms().get("Estado") or "PP_WAITING_REQUEST")
            self.set_message("Ha habido un problema. Repite lo último, por favor.", "Ha habido un problema. Repítelo.")

    def _validate_response(self):
        prev = self._prev_parms()
        prev_pedidos = self._normalize_pedidos(prev.get("Pedido"))
        llm = self.chatGPTResponse
        texto = norm(self.userMessageText)
        confirmando = prev.get("Estado") == "PP_CONFIRM" and prev.get("Validado") == "Si"

        if es_ruido(self.userMessageText):
            # Silencio o alucinación del reconocimiento de voz: no se toca nada y se pide repetir.
            self.chatGPTResponse = copy.deepcopy(self.prevState)
            self._set_state(prev.get("Estado") or "PP_WAITING_REQUEST", prev.get("Validado") or "No")
            if confirmando:
                self.set_message("No te he oído bien. ¿Confirmo el pedido? Di sí o no.", "No te he oído. ¿Confirmo? Di sí o no.")
            else:
                self.set_message("No te he oído bien. Repítelo, por favor.", "No te he oído bien. Repítelo.")
            return

        if not isinstance(llm, dict) or not isinstance(llm.get("ModelParms"), dict):
            self.chatGPTResponse = copy.deepcopy(self.prevState)
            if texto in EXIT_WORDS:
                self._set_state("PP_EXIT")
                return
            self.set_message("No te he entendido. ¿Puedes repetirlo?")
            return

        parms = llm["ModelParms"]
        propuesto = parms.get("Estado") if parms.get("Estado") in self.VALID_STATES else None
        pedidos = self._normalize_pedidos(parms.get("Pedido"))
        pedidos = self._sin_restos_de_otra_granja(pedidos, prev_pedidos, texto)
        # Nunca confiamos en ModelName/Validado del LLM: el estado lo decide el backend.
        self.chatGPTResponse = {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {"Pedido": pedidos, "Estado": propuesto or "PP_CAPTURE", "Validado": "No"},
            "Message_text": str(llm.get("Message_text") or ""),
            "Message_voice": str(llm.get("Message_voice") or ""),
        }
        if prev.get("PreordenId") is not None:  # del estado anterior, nunca del LLM
            self.chatGPTResponse["ModelParms"]["PreordenId"] = prev["PreordenId"]
        misma = not pedidos or _esencia(pedidos) == _esencia(prev_pedidos)
        # un "sí" con un pedido sin líneas y misma granja no enmienda nada (reemisión vacía del LLM)
        sin_enmienda = misma or (not _esencia(pedidos) and {p["Granja"] for p in pedidos} <= {"", (prev_pedidos or [{}])[0].get("Granja")})
        # ponytail: los ya creados solo valen para el mismo pedido (reintento, pregunta, silencio). Un "no" o un
        # pedido cambiado se crea entero: conservarlos saltaría los primeros N del pedido nuevo (quedan en Brain).
        if prev.get("Creados") and (texto in YES_WORDS or (sin_enmienda and texto not in NO_WORDS)):
            self.chatGPTResponse["ModelParms"]["Creados"] = list(prev["Creados"])

        if texto in EXIT_WORDS or propuesto == "PP_EXIT":
            self._set_state("PP_EXIT")
            return

        if OTRO_AGENTE.search(texto):
            propuesto = "PP_OTRO_AGENTE"
            self._set_state(propuesto)

        if propuesto in self.INFO_STATES:
            if not pedidos:
                self.chatGPTResponse["ModelParms"]["Pedido"] = prev_pedidos
            # Una consulta no cambia el pedido en curso: el LLM suele devolverlo solo con la granja preguntada
            # (sin líneas). La consulta usa esa granja; después se repone el pedido previo (ver processResponse).
            self._en_curso = (prev_pedidos, confirmando)
            if prev.get("Sugerencia"):  # una pregunta en medio no retira la propuesta
                self.chatGPTResponse["ModelParms"]["Sugerencia"] = prev["Sugerencia"]
            return

        if not prev_pedidos and (prev.get("Estado") or "PP_WAITING_REQUEST") == "PP_WAITING_REQUEST" \
                and self._ofrecer_preorden(pedidos):
            return

        if confirmando and (texto in YES_WORDS or (propuesto == "PP_CREATE" and _es_si(texto) and sin_enmienda)):
            # Se crea lo que el usuario vio en el resumen, no la reemision del LLM.
            self._validate_and_route(prev_pedidos, crear=True)
            return
        if confirmando and texto == "espera" and prev.get("PreordenId") is not None:
            # "espera" no es un "no": la pre-orden sigue pendiente y se vuelve a preguntar
            self.chatGPTResponse["ModelParms"]["Pedido"] = prev_pedidos
            self._set_state("PP_CONFIRM", "Si")
            self.set_message("Vale, lo dejo preparado. ¿Lo confirmo? Di sí o no.", "¿Lo confirmo? Di sí o no.")
            return
        if confirmando and texto in NO_WORDS and prev.get("PreordenId") is not None:
            self._marcar_preorden(prev["PreordenId"], "descartada", granja=(prev_pedidos or [{}])[0].get("Granja"))
            self.chatGPTResponse["ModelParms"].pop("PreordenId", None)
            self.chatGPTResponse["ModelParms"]["Pedido"] = []
            self._set_state("PP_CAPTURE")
            self.set_message("De acuerdo. ¿Qué quieres pedir?", "¿Qué quieres pedir?")
            return
        if confirmando and texto in NO_WORDS:
            self.chatGPTResponse["ModelParms"]["Pedido"] = prev_pedidos
            self._set_state("PP_CAPTURE")
            self.set_message("De acuerdo. ¿Qué quieres cambiar?", "¿Qué quieres cambiar?")
            return
        if confirmando and misma:
            # Ni sí, ni no, ni un cambio: se vuelve a preguntar, diciendo qué hace falta.
            self.chatGPTResponse["ModelParms"]["Pedido"] = prev_pedidos
            self._set_state("PP_CONFIRM", "Si")
            self.set_message("No te he entendido. ¿Confirmo el pedido? Di sí o no.", "¿Confirmo el pedido? Di sí o no.")
            return

        if MENOS.search(texto) and pedidos:
            # "menos cinco mil kilos": el LLM se queda con 5000 y pierde el signo. Se preguntan los kilos.
            for p in pedidos:
                for linea in p.get("Lineas") or []:
                    for lp in linea.get("LineasPienso") or []:
                        lp["Kilos"] = ""
            self.chatGPTResponse["ModelParms"]["Pedido"] = pedidos
            self._set_state("PP_CAPTURE")
            self.set_message("Los kilos tienen que ser un número mayor que cero. ¿Cuántos kilos?", "¿Cuántos kilos?")
            return

        if not pedidos:
            if propuesto in (None, "PP_WAITING_REQUEST") and not prev_pedidos:
                if prev.get("Estado") == "PP_CAPTURE":
                    self._validate_and_route(prev_pedidos, crear=False)
                    return
                self._set_state("PP_WAITING_REQUEST")
                if not self.chatGPTResponse["Message_text"]:
                    self.set_message("Puedo preparar un pedido de pienso. ¿Para qué granja?",
                                     "¿Para qué granja es el pedido?")
                return
            pedidos = prev_pedidos

        self._validate_and_route(pedidos, crear=False)

    def _ofrecer_preorden(self, pedidos):
        """Conversación nueva con una pre-orden pendiente (SDD_PREVISION §8): se rellena el pedido y se pregunta.
        Nunca crea: el "sí" pasa por PP_CONFIRM como cualquier pedido (I6). True si la ofrece."""
        if "preorden_pendiente" not in self.brain_api:
            return False
        try:
            # Las líneas propias del usuario mandan. Si nombra una granja, solo la pre-orden de esa granja.
            if any(p.get("Lineas") for p in pedidos):
                return False
            nombradas = {self._resolve_farm(p["Granja"]) for p in pedidos if p.get("Granja")}
            if len(nombradas) > 1 or None in nombradas:
                return False
            pre = self.brain_api["preorden_pendiente"](granja=next(iter(nombradas), None))
            if not pre or (nombradas and pre["granja"] not in nombradas):
                return False
            resultado = self.validatePedido([dict(default_pedido(), Granja=pre["granja"], Lineas=pre["lineas"])])
        except Exception:
            self._log_error("preorden")
            return False
        if not resultado["ok"]:
            self._marcar_preorden(pre["id"], "caducada", granja=pre["granja"])
            return False
        parms = self.chatGPTResponse["ModelParms"]
        parms["Pedido"] = resultado["pedidos"]
        parms["PreordenId"] = pre["id"]
        self._set_state("PP_CONFIRM", "Si")
        texto, _ = resumen(resultado["pedido"], resultado["pedidos"])
        nombre = pre.get("nombre") or "la granja {}".format(pre["granja"])
        dias = pre.get("dias_hasta_vacio")
        aviso = ""
        if dias is not None:
            aviso = "Te quedarías sin pienso en {}. ".format(dias_txt(dias))
        filas = texto.split("\n")[1:-1]  # sin "Granja..., lote" ni "¿Confirmo?": va en la frase
        self.set_message("Tengo preparado un pedido para {}:\n{}\n{}¿Lo confirmo? Di sí o no.".format(
            nombre, "\n".join(filas), aviso), "Tengo un pedido preparado para {}. ¿Lo confirmo?".format(nombre))
        return True

    def _aceptar_preorden(self, id, pedido_id, granja):
        """Tras crear: la pre-orden ofrecida, o si el usuario dictó su propio pedido, la pendiente de esa granja.
        Si quedara pendiente se ofrecería otra vez en la próxima conversación: pedido doble."""
        if id is None and "preorden_pendiente" in self.brain_api:
            try:
                id = (self.brain_api["preorden_pendiente"](granja=granja) or {}).get("id")
            except Exception:
                self._log_error("preorden")
        if id is not None:
            self._marcar_preorden(id, "aceptada", pedido_id, granja)

    def _marcar_preorden(self, id, estado, pedido_id=None, granja=None):
        """PreordenId llega del estado del cliente: con granja, prevision solo marca si es de esa granja y pendiente."""
        try:
            self.brain_api["preorden_marcar"](id, estado, pedido_id, granja)
        except Exception:
            self._log_error("preorden_marcar")  # la pre-orden queda pendiente; la conversación sigue

    def _validate_and_route(self, pedidos, crear, en_curso=False):
        resultado = self.validatePedido(pedidos)
        parms = self.chatGPTResponse["ModelParms"]
        parms["Pedido"] = resultado["pedidos"]
        prev_granja = (self._normalize_pedidos(self._prev_parms().get("Pedido")) or [{}])[0].get("Granja")
        if resultado["pedido"].get("Granja") != prev_granja:
            parms.pop("PreordenId", None)  # cambió de granja: ya no es la pre-orden
        parms.pop("Sugerencia", None)
        problema = resultado["problem"]
        sugerencia = (resultado["info"] or {}).get("sugerencia")
        if not crear and problema and problema["code"] == "MISSING" and problema["campo"] == "Pienso" and sugerencia:
            if _acepta(self.userMessageText, bool(self._prev_parms().get("Sugerencia"))):
                # El usuario acepta la propuesta: se valida como si la hubiera dictado (nunca se crea aquí).
                con_sugerencia = copy.deepcopy(resultado["pedido"])
                con_sugerencia["Lineas"] = copy.deepcopy(sugerencia)
                return self._validate_and_route([con_sugerencia], crear=False)
            parms["Sugerencia"] = sugerencia  # el LLM la ve en el estado previo si el usuario la modifica
        if not resultado["ok"]:
            self._set_state("PP_CAPTURE")
            texto = problema["text"]
            if en_curso:
                p = resultado["pedido"]
                ya = "Pedido en curso: granja {}{}.".format(p.get("Granja"), ", lote " + p["LoteGranja"] if p.get("LoteGranja") else "")
                texto = ya + "\n" + texto
            self.set_message(texto, problema["voice"])
            return
        if crear:
            self._set_state("PP_CREATE", "Si")
            return
        texto, voz = resumen(resultado["pedido"], resultado["pedidos"])
        self._set_state("PP_CONFIRM", "Si")
        self.set_message(texto, voz)

    def processResponse(self):
        if es_ruido(self.userMessageText):
            return  # validateResponse ya pidió repetir; nada que ejecutar
        parms = self.chatGPTResponse["ModelParms"]
        estado = parms.get("Estado")
        if estado in self.EXIT_STATES:
            self.end_conversation()
            self.set_message("Hasta luego. Pedido no creado.", "Hasta luego.")
            return
        if estado in self.INFO_STATES:
            en_curso, confirmaba = getattr(self, "_en_curso", ([], False))
            if estado == "PP_INFO_PEDIDO" and en_curso:
                parms["Pedido"] = copy.deepcopy(en_curso)  # "¿cómo va el pedido?" habla del que está en curso
            try:
                self.handle_info_state(estado)
            except Exception:
                self._log_error("handle_info_state")
                self._set_state("PP_CAPTURE" if parms.get("Pedido") else "PP_WAITING_REQUEST")
                self.set_message("No puedo consultar los datos ahora. Inténtalo de nuevo.")
            if en_curso and estado != "PP_INFO_PEDIDO":
                parms["Pedido"] = copy.deepcopy(en_curso)
                if confirmaba:  # caso real: tras "¿qué granjas tengo?" el pedido confirmable se perdía
                    self._set_state("PP_CONFIRM", "Si")
                    self.set_message(self.chatGPTResponse["Message_text"] + "\n¿Confirmo el pedido? Di sí o no.",
                                     self.chatGPTResponse["Message_voice"])
                elif parms.get("Estado") == "PP_WAITING_REQUEST":
                    self._set_state("PP_CAPTURE")
            return
        if estado != "PP_CREATE":
            return
        if parms.get("Validado") != "Si":  # no deberia pasar: validateResponse lo garantiza
            self._set_state("PP_CAPTURE")
            self.set_message("El pedido no está validado. ¿Qué quieres pedir?")
            return

        pedidos = parms["Pedido"]
        creados = list(parms.get("Creados") or [])  # ids ya creados en un intento anterior: nunca se repiten
        for pedido in pedidos[len(creados):]:
            try:
                creado = self.createPedido(pedido)
            except Exception:
                self._log_error("createPedido")
                parms["Creados"] = creados
                self._set_state("PP_CONFIRM", "Si")
                if creados:
                    self.set_message("Creados: {}. Faltan {} pedidos. ¿Lo intento otra vez?".format(
                        ", ".join(str(c["pedido_id"]) for c in creados), len(pedidos) - len(creados)),
                        "Solo se ha creado una parte. ¿Lo intento otra vez?")
                else:
                    self.set_message("No he podido crear el pedido. ¿Lo intento otra vez?")
                return
            creados.append({"pedido_id": creado.get("pedido_id"), "kilos_totales": creado.get("kilos_totales")})
        parms["Creados"] = creados
        ids = [c["pedido_id"] for c in creados]
        parms["PedidoId"] = ids[0] if len(ids) == 1 else ids
        self._aceptar_preorden(parms.get("PreordenId"), parms["PedidoId"], pedidos[0]["Granja"])
        kilos = [c["kilos_totales"] for c in creados]
        kilos_txt = fmt_kg(sum(kilos)) if None not in kilos else "?"
        if len(ids) == 1:
            self.set_message("Pedido {} creado: {} kg para la granja {}.".format(ids[0], kilos_txt, pedidos[0]["Granja"]),
                             "Pedido creado.")
        else:
            self.set_message("Pedidos {} creados: {} kg para la granja {}.".format(
                ", ".join(str(i) for i in ids), kilos_txt, pedidos[0]["Granja"]),
                "{} pedidos creados.".format(len(ids)))
        if self.should_end_conversation_after_create(creados):
            self.end_conversation()

    def validatePedido(self, pedido):
        return validate_pedido(pedido, self.brain_api)

    def handle_info_state(self, estado):
        parms = self.chatGPTResponse["ModelParms"]
        pedidos = parms.get("Pedido") or []
        pedido = copy.deepcopy(pedidos[0]) if pedidos else default_pedido()
        pedido["Lineas"] = [l for p in pedidos for l in p.get("Lineas") or []]  # pedido dividido -> uno
        parms["Validado"] = "No"
        parms["Estado"] = "PP_CAPTURE" if pedidos else "PP_WAITING_REQUEST"

        if estado == "PP_INFO_FARMS":
            farms = self.brain_api["get_farms"](vigente_only=True).get("farms", [])
            self.set_message("Granjas:\n" + _cinco(["{} {}".format(f["Granja"], f.get("Nombre", "")) for f in farms], "\n"),
                             "Te muestro las granjas en pantalla.")
            return
        if estado == "PP_OTRO_AGENTE":
            seguir = "\nSi no, sigo con el pedido." if pedidos else ""
            if OTRO_AGENTE.search(norm(self.userMessageText)):
                self.set_message("Eso es un recordatorio. Di «salir» y elige Recordatorios." + seguir,
                                 "Eso es un recordatorio. Di salir y elige Recordatorios.")
            else:
                self.set_message("Solo puedo ayudarte con pedidos de pienso y los datos de tus granjas." + seguir,
                                 "Solo puedo ayudarte con pedidos de pienso.")
            return
        if estado == "PP_INFO_PEDIDO" and not pedidos:
            estado = "PP_INFO_HISTORIAL"  # "¿tengo algún pedido?" sin pedido en curso: los ya hechos
        if estado == "PP_INFO_HISTORIAL":
            self._info_historial(pedido.get("Granja"), en_curso=bool(pedidos))
            return
        if estado == "PP_INFO_PEDIDO":
            # Completo -> resumen y "¿Confirmo?"; si no, lo capturado y la siguiente pregunta.
            self._validate_and_route(pedidos, crear=False, en_curso=True)
            return
        if estado == "PP_INFO_LIMITES":
            filas = ["Mínimo {} kg por pedido.".format(KILOS_MIN_PEDIDO),
                     "Más de {} kg se reparte en varios pedidos.".format(KILOS_MAX_PEDIDO)]
            info = self.validatePedido([dict(pedido, Lineas=[])])["info"] if pedido.get("Granja") else None
            if info:
                filas.append("Silos de {}: {}.".format(info["granja"], ", ".join(
                    "{} ({} kg)".format(s, fmt_kg(c)) for s, c in list(info["silos"].items())[:5])))
                if "objetivo" in info:
                    filas.insert(0, "Granja {}, etapa {}: {} de {} a {} kg.".format(
                        info["granja"], info["objetivo"], info["pienso_objetivo"], KILOS_MIN_PEDIDO,
                        fmt_kg(int(info["hasta_objetivo"]))) if info["sugerencia"] else
                        "Granja {}: la etapa {} ya no admite otro pedido.".format(info["granja"], info["etapa"]))
            self.set_message("\n".join(filas), "Mínimo cinco mil kilos por pedido. Te muestro el detalle.")
            return

        granja = self._resolve_farm(pedido.get("Granja"))
        if not granja:
            self.set_message("¿De qué granja? Dime el código o el nombre.", "¿De qué granja?")
            return
        if estado == "PP_INFO_LOTE":
            self._info_lote(granja)
            return
        if estado == "PP_INFO_SILOS":
            silos = self.brain_api["get_farm_silos"](granja).get("silos", [])
            self.set_message("Silos de {}: ".format(granja) + _cinco(
                ["{} ({} kg)".format(s["Silo"], fmt_kg(s["Capacidad"])) for s in silos]),
                "Te muestro los silos en pantalla.")
            return
        program = self.brain_api["get_farm_program"](granja).get("program") or {}
        rows = program.get("rows") or []
        if str(program.get("program_type")).upper() == "MADRES":
            texto = "Granja {}: cada silo lleva su pienso.\n".format(granja) + _cinco(
                ["Silo {}: {}".format(r["Silo"], r["Pienso"]) for r in rows], "\n")
        else:
            actual = max([int(float(r["Etapa"])) for r in rows if float(r["Real"] or 0) > 0] or [None], key=lambda e: e or 0)
            texto = "Granja {}, pienso por etapa:\n".format(granja) + _cinco(
                ["Etapa {} {}: {} de {} kg{}".format(int(float(r["Etapa"])), r["Pienso"], fmt_kg(r["Real"]), fmt_kg(r["Prevista"]),
                                                    " (ahora)" if int(float(r["Etapa"])) == actual else "")
                 for r in rows], "\n")
        self.set_message(texto, "Te muestro los piensos de la granja en pantalla.")

    def _info_historial(self, granja_txt, en_curso):
        """Pedidos ya hechos: Brain no los lista, salen del log de turnos del UNO Q (solo los del reloj)."""
        granja = self._resolve_farm(granja_txt)
        hechos = self.brain_api.get("watch_orders", lambda granja=None: [])(granja)
        donde = " para la granja {}".format(granja) if granja else ""
        siguiente = "" if en_curso else "\n¿Para qué granja quieres pedir?"
        if not hechos:
            self.set_message("No hay pedidos hechos desde el reloj{}.{}".format(donde, siguiente),
                             "No hay pedidos hechos desde el reloj.")
            return
        filas = ["{} · {} · {} kg {} · {}".format(h["ids"], h["granja"], fmt_kg(h["kilos"]), "+".join(h["piensos"]),
                                                  insights.fecha_corta(h["ts"])) for h in hechos]
        self.set_message("Pedidos desde el reloj{}:\n{}{}".format(donde, _cinco(filas, "\n"), siguiente),
                         "Tienes un pedido hecho desde el reloj. Te lo muestro." if len(hechos) == 1 else
                         "Tienes {} pedidos hechos desde el reloj. Te los muestro.".format(len(hechos)))

    def _info_lote(self, granja):
        """Lote activo (Brain) + estimación de la etapa + clima (SQLite). Solo lectura, nunca toca el pedido."""
        lots = self.brain_api["get_farm_lots"](granja).get("lots", [])
        program = self.brain_api["get_farm_program"](granja).get("program") or {}
        info = insights.lote(lots, program.get("rows"))
        if not info:
            self.set_message("La granja {} no tiene lote activo.".format(granja), "No tiene lote activo.")
            return
        madres = str(program.get("program_type")).upper() == "MADRES"
        filas = ["Lote {} de {}: {} {}, {} días.".format(", ".join(info["lotes"]), granja, info["animales"],
                                                         "madres" if madres else "animales", info["dias"])]
        voz = "Lote {}: {} animales, {} días.".format(info["lotes"][0], info["animales"], info["dias"])
        if "kg_animal" in info:
            filas.append("Consumo {} kg: {} kg/animal.".format(fmt_kg(info["total"]),
                                                              "{:.1f}".format(info["kg_animal"]).replace(".", ",")))
            if not info["pendiente"]:
                filas.append("Etapa {} ({}) completa.{}".format(
                    info["etapa"], info["pienso"], " Siguiente: {}.".format(info["siguiente"]) if info["siguiente"] else ""))
            elif info["dias_etapa"] is None:
                filas.append("Etapa {} ({}): faltan {} kg. Varios lotes: sin estimación de días.".format(
                    info["etapa"], info["pienso"], fmt_kg(math.ceil(info["pendiente"]))))
            else:
                filas.append("Etapa {} ({}): faltan {} kg, unos {} días (estimado).".format(
                    info["etapa"], info["pienso"], fmt_kg(math.ceil(info["pendiente"])), info["dias_etapa"]))
                voz += " Etapa {} en unos {} días.".format(info["etapa"], info["dias_etapa"])
        else:
            filas.append("Brain no da consumo de esta granja.")
        localidad = (program.get("farm") or {}).get("Localidad")
        dias = self.brain_api.get("weather", lambda localidad: [])(localidad) if localidad else []
        caliente = insights.calor(dias)
        if caliente:
            filas.append("Calor: {:.0f} °C el {}. Puede bajar el consumo.".format(
                caliente["tmax"], caliente["fecha"][8:10] + "/" + caliente["fecha"][5:7]))
            voz += " Aviso de calor."
        elif dias:
            filas.append("{}: máx {:.0f} °C.".format(localidad.capitalize(), max(d["tmax"] for d in dias)))
        self.set_message("\n".join(filas), voz)

    def _sin_restos_de_otra_granja(self, pedidos, prev_pedidos, texto):
        """Al cambiar de granja, el LLM copia del pedido anterior el lote y las líneas de la granja vieja
        (caso real 29/11: "granja 1" heredó el lote 04 de la granja 6 y el agente se quedó preguntando
        "El lote 04 no está activo"). Lo copiado se descarta; lo que el usuario dice en esta frase se queda."""
        if not pedidos or not prev_pedidos:
            return pedidos
        antes = str(prev_pedidos[0].get("Granja") or "").strip()
        ahora = str(pedidos[0].get("Granja") or "").strip()
        if not antes or not ahora or ahora == antes:
            return pedidos
        try:
            if self._resolve_farm(ahora) in (None, self._resolve_farm(antes)):
                return pedidos  # misma granja dicha de otra forma, o aún sin resolver: no se toca
        except Exception:
            self._log_error("_sin_restos_de_otra_granja")
            return pedidos
        lineas_previas = [l for p in prev_pedidos for l in p.get("Lineas") or []]
        for p in pedidos:
            if p.get("LoteGranja") and "lote" not in texto:
                p["LoteGranja"] = ""
            if p.get("Lineas") == lineas_previas:
                p["Lineas"] = []
        return pedidos

    def _resolve_farm(self, texto):
        if not str(texto or "").strip():
            return None
        farms = self.brain_api["get_farms"](vigente_only=False).get("farms", [])
        r = resolve(texto, [(f["Granja"], f.get("Nombre", "")) for f in farms])
        return r["value"] if r["status"] == "ok" else None

    def createPedido(self, pedido):
        resultado = self.brain_api["create_pedido"](
            granja=pedido["Granja"],
            fecha_pedido=pedido["FechaPedido"],
            lote_granja=pedido["LoteGranja"],
            lines=flatten_lines(pedido),
            metadata={"source": "watch"},
            observaciones=pedido.get("Observaciones", ""),
        )
        creado = (resultado or {}).get("pedido")
        if not isinstance(creado, dict) or creado.get("pedido_id") is None:
            raise ValueError("brain no devolvio pedido_id")
        return creado

    def should_end_conversation_after_create(self, created_result):
        return True

    def set_message(self, message_text, message_voice=None):
        self.chatGPTResponse["Message_text"] = message_text
        self.chatGPTResponse["Message_voice"] = message_voice or message_text

    def build_result(self):
        reply_text = (self.chatGPTResponse.get("Message_text") or "").strip()
        reply_voice = (self.chatGPTResponse.get("Message_voice") or reply_text).strip()
        return {
            "reply": reply_text or "No tengo una respuesta valida ahora mismo.",
            "voice_reply": reply_voice or reply_text,
            "delete_conversation": self.delete_conversation_requested,
            "agent_state": self.chatGPTResponse,
        }
