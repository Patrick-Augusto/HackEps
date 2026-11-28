"""UNO Q status lights for the agent server: LED matrix (STM32, via arduino-router) + Linux RGB LED.

serve.py calls thinking() / finished(...); a health thread shows "offline" when the ngrok
tunnel is gone. Everything runs on one background thread and swallows its own errors:
a broken LED must never delay or break a reply to the watch.
Matrix modes are defined in leds_mcu/leds_mcu.ino.
"""
import json
import queue
import socket
import threading
import time
import urllib.request

ROUTER_SOCK = "/var/run/arduino-router.sock"
RGB = "/sys/class/leds/%s:user/brightness"
IDLE, THINKING, OK, ORDER, REMINDER, ERROR, OFFLINE = range(7)
HEALTH_EVERY_S = 20

_q = queue.Queue()
_online = True
_msgid = 0


def _rpc(mode):
    """msgpack-rpc request [0, id, "led_mode", [mode]], hand-encoded (all values are tiny ints)."""
    global _msgid
    _msgid = (_msgid + 1) % 128
    name = b"led_mode"
    packet = bytes([0x94, 0x00, _msgid, 0xA0 | len(name)]) + name + bytes([0x91, mode])
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        s.connect(ROUTER_SOCK)
        s.sendall(packet)
        s.recv(64)  # [1, id, err, result]; the MCU echoes the mode


def _rgb(red, green, blue):
    for color, on in (("red", red), ("green", green), ("blue", blue)):
        with open(RGB % color, "w") as f:
            f.write("1" if on else "0")


def _show(mode):
    _rpc(mode)
    if mode == THINKING:
        _rgb(0, 0, 1)
    elif mode in (ERROR, OFFLINE):
        _rgb(1, 0, 0)
    else:
        _rgb(0, 1, 0)


def _base():
    return IDLE if _online else OFFLINE


def _worker():
    while True:
        mode = _q.get()
        try:
            _show(mode)
        except Exception:
            pass  # ponytail: LEDs are decoration; journald already has the real errors
        if mode == ERROR:  # the matrix falls back by itself; the RGB LED needs a nudge
            threading.Timer(3, lambda: _q.put(_base())).start()


def _tunnel_up():
    try:
        with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=3) as r:
            return any(t["public_url"].startswith("https") for t in json.load(r).get("tunnels", []))
    except Exception:
        return False


def _health():
    global _online
    while True:
        up = _tunnel_up()
        if up != _online:
            _online = up
            _q.put(_base())
        time.sleep(HEALTH_EVERY_S)


def start():
    threading.Thread(target=_worker, daemon=True).start()
    threading.Thread(target=_health, daemon=True).start()
    _q.put(IDLE)


def thinking():
    _q.put(THINKING)


def finished(status, estado, delete_conversation, llm_error):
    _q.put(outcome(status, estado, delete_conversation, llm_error))
    if not _online:
        _q.put(OFFLINE)


def outcome(status, estado, delete_conversation, llm_error):
    """Which animation a finished /agent turn gets. A failed create stays in *_CONFIRM, so
    *_CREATE together with delete_conversation means Brain really created it."""
    if status >= 500 or llm_error:
        return ERROR
    if delete_conversation and estado == "PP_CREATE":
        return ORDER
    if delete_conversation and estado == "REM_CREATE":
        return REMINDER
    return OK


if __name__ == "__main__":
    assert outcome(200, "PP_CREATE", True, None) == ORDER
    assert outcome(200, "PP_CONFIRM", False, None) == OK
    assert outcome(200, "REM_CREATE", True, None) == REMINDER
    assert outcome(500, "REM_CAPTURE", False, None) == ERROR
    assert outcome(200, "PP_CAPTURE", False, "Timeout()") == ERROR
    # Demo on the board: python3 tools/unoq/leds.py  -> plays every animation once
    for m in (THINKING, OK, ORDER, REMINDER, ERROR, OFFLINE, IDLE):
        print("mode", m, flush=True)
        _show(m)
        time.sleep(4)
