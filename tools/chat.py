"""Terminal chat with the agents, keeping state the way Brain does (SDD §9.2).

  python tools/chat.py Recordatorios            -> POST to the running app.py (REAL creates!)
  python tools/chat.py PedidoPienso --dry-run   -> in-process, real LLM + real Brain reads,
                                                   create/cancel stubbed: nothing is created

Without --dry-run, a confirmed order/reminder is real data in Brain: log its id in
QA_PLAN §6 and use 2027 dates for reminders that should not ring.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402

import config  # noqa: E402


def stubbed_turn(agent_name, text, state):
    # Importing app is safe: registration with Brain only runs under its __main__.
    import app
    from PedidoPienso.PedidoPiensoAgent import PedidoPiensoAgent
    from PedidoPienso.PedidoPiensoPrompt import PedidoPiensoPrompt
    from Recordatorios.ReminderAgent import ReminderAgent
    from Recordatorios.ReminderPrompt import ReminderPrompt

    payload = {"user_text": text, "previous_state": state}
    if agent_name == "PedidoPienso":
        api = app.build_pedido_pienso_brain_api()
        api["create_pedido"] = lambda **kw: {"pedido": {
            "pedido_id": "DRYRUN", "kilos_totales": float(sum(l["kilos"] for l in kw["lines"])),
            "lineas": kw["lines"]}}
        agent, prompt = PedidoPiensoAgent(payload, api, logger=app.logger), PedidoPiensoPrompt
    else:
        api = app.build_recordatorios_brain_api()
        api["create_reminder"] = lambda **kw: {"reminder": dict(kw, reminder_id="DRYRUN")}
        api["cancel_reminder"] = lambda reminder_id: {"updated": True, "reminder": {"reminder_id": reminder_id}}
        agent, prompt = ReminderAgent(payload, api, logger=app.logger), ReminderPrompt
    return app.run_llm_agent(agent, prompt)


def http_turn(agent_name, text, state):
    return requests.post("http://127.0.0.1:%d/agent" % config.LOCAL_PORT, json={
        "device_id": config.DEVICE_ID, "agent": agent_name, "selected_agent": agent_name,
        "user_text": text, "previous_state": state}, timeout=90).json()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    agent_name = args[0] if args else "PedidoPienso"
    turn = stubbed_turn if "--dry-run" in sys.argv else http_turn
    print("[%s | %s] linha vazia sai" % (agent_name, "dry-run" if turn is stubbed_turn else "REAL"))

    state = None
    while True:
        text = input("> ").strip()
        if not text:
            break
        r = turn(agent_name, text, state)
        print(r.get("reply"))
        print("  [voz]", r.get("voice_reply"))
        print("  [estado]", json.dumps((r.get("agent_state") or {}).get("ModelParms"), ensure_ascii=False))
        if r.get("delete_conversation"):
            print("  [conversa encerrada]")
            state = None
        else:
            state = r.get("agent_state")


if __name__ == "__main__":
    main()
