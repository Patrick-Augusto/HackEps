import copy

from PedidoPienso.pp_matching import norm, resolve
from PedidoPienso.pp_rules import (
    default_pedido, flatten_lines, fmt_kg, resumen, validate_pedido,
)

# Respuestas cortas que deciden el flujo sin depender del LLM.
EXIT_WORDS = {"salir", "sal", "cancelar", "cancela", "terminar", "termina", "adios", "fin", "salir del agente"}
YES_WORDS = {"si", "si confirmo", "confirmo", "confirma", "vale", "adelante", "ok", "de acuerdo", "si adelante", "correcto"}
NO_WORDS = {"no", "no gracias", "espera"}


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
        # Nunca confiamos en ModelName/Validado del LLM: el estado lo decide el backend.
        self.chatGPTResponse = {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {"Pedido": pedidos, "Estado": propuesto or "PP_CAPTURE", "Validado": "No"},
            "Message_text": str(llm.get("Message_text") or ""),
            "Message_voice": str(llm.get("Message_voice") or ""),
        }

        if texto in EXIT_WORDS or propuesto == "PP_EXIT":
            self._set_state("PP_EXIT")
            return

        if propuesto in self.INFO_STATES:
            if not pedidos:
                self.chatGPTResponse["ModelParms"]["Pedido"] = prev_pedidos
            return

        confirmando = prev.get("Estado") == "PP_CONFIRM" and prev.get("Validado") == "Si"
        if confirmando and (texto in YES_WORDS or propuesto == "PP_CREATE"):
            # Se crea lo que el usuario vio en el resumen, no la reemision del LLM.
            self._validate_and_route(prev_pedidos, crear=True)
            # ponytail: los ya creados solo sobreviven al reintento del "sí"; si el usuario cambia el pedido
            # tras un fallo parcial, el nuevo pedido se crea entero (los creados quedan en Brain).
            self.chatGPTResponse["ModelParms"]["Creados"] = list(prev.get("Creados") or [])
            return
        if confirmando and texto in NO_WORDS:
            self.chatGPTResponse["ModelParms"]["Pedido"] = prev_pedidos
            self._set_state("PP_CAPTURE")
            self.set_message("De acuerdo. ¿Qué quieres cambiar?", "¿Qué quieres cambiar?")
            return

        if not pedidos:
            if propuesto in (None, "PP_WAITING_REQUEST") and not prev_pedidos:
                self._set_state("PP_WAITING_REQUEST")
                if not self.chatGPTResponse["Message_text"]:
                    self.set_message("Puedo preparar un pedido de pienso. ¿Para qué granja?",
                                     "¿Para qué granja es el pedido?")
                return
            pedidos = prev_pedidos

        self._validate_and_route(pedidos, crear=False)

    def _validate_and_route(self, pedidos, crear):
        resultado = self.validatePedido(pedidos)
        self.chatGPTResponse["ModelParms"]["Pedido"] = resultado["pedidos"]
        if not resultado["ok"]:
            problema = resultado["problem"]
            self._set_state("PP_CAPTURE")
            self.set_message(problema["text"], problema["voice"])
            return
        if crear:
            self._set_state("PP_CREATE", "Si")
            return
        texto, voz = resumen(resultado["pedido"], resultado["pedidos"])
        self._set_state("PP_CONFIRM", "Si")
        self.set_message(texto, voz)

    def processResponse(self):
        parms = self.chatGPTResponse["ModelParms"]
        estado = parms.get("Estado")
        if estado in self.EXIT_STATES:
            self.end_conversation()
            self.set_message("Hasta luego. Pedido no creado.", "Hasta luego.")
            return
        if estado in self.INFO_STATES:
            try:
                self.handle_info_state(estado)
            except Exception:
                self._log_error("handle_info_state")
                self._set_state("PP_CAPTURE" if parms.get("Pedido") else "PP_WAITING_REQUEST")
                self.set_message("No puedo consultar los datos ahora. Inténtalo de nuevo.")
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
        if estado == "PP_INFO_PEDIDO":
            if pedido.get("Lineas") and pedido.get("LoteGranja"):
                texto, _ = resumen(pedido)
                self.set_message(texto.rsplit("\n", 1)[0], "Te muestro el pedido en pantalla.")
            else:
                self.set_message("Aún no hay pedido completo. ¿Para qué granja?", "Aún no hay pedido completo.")
            return

        granja = self._resolve_farm(pedido.get("Granja"))
        if not granja:
            self.set_message("¿De qué granja? Dime el código o el nombre.", "¿De qué granja?")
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
            texto = "Programa {}: ".format(granja) + _cinco(
                ["silo {} {}".format(r["Silo"], r["Pienso"]) for r in rows])
        else:
            texto = "Programa {}: ".format(granja) + _cinco(
                ["E{} {} {}/{} kg".format(r["Etapa"], r["Pienso"], fmt_kg(r["Real"]), fmt_kg(r["Prevista"]))
                 for r in rows])
        self.set_message(texto, "Te muestro el programa en pantalla.")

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
