"""Invariants I1-I5 (BLUEPRINT §2). Run before every PR: python tools/check.py

Compares against the template commit, not origin/main, so an already-merged
bad change can never "approve" itself.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = "f569dcd"
CONFIG_KEYS = ("DEVICE_ID", "PUBLIC_ENDPOINT_URL", "LOCAL_PORT", "BRAIN_BASE_URL")  # BRAIN_BASE_URL: organizers moved Brain (29/11)
# M-03 (OTA kept) + S15 fonts: these files are legitimately changed vs upstream.
FIRMWARE_ALLOWED = {
    "watch_chatbot/watch_ui.cpp", "watch_chatbot/watch_app.cpp", "watch_chatbot/watch_app.h",
    "watch_chatbot/watch_fonts.h", "watch_chatbot/watch_chatbot.ino", "watch_chatbot/watch_ota.cpp",
    # BOOT confirms the pre-order from the alarm: allowed by the challenge owner's ruling (BLUEPRINT §6, I3 row).
    "watch_chatbot/watch_network.cpp", "watch_chatbot/watch_runtime.cpp", "watch_chatbot/watch_audio.cpp",
    "watch_chatbot/preorden_secret.h.example",
}


def run(*cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def i1():
    r = run("git", "diff", "--quiet", TEMPLATE, "--", "app.py", "call_LLM.py", "requirements.txt")
    return r.returncode == 0, "app.py / call_LLM.py / requirements.txt changed"


def i2():
    diff = run("git", "diff", "-U0", TEMPLATE, "--", "config.py").stdout.splitlines()
    bad = [line for line in diff
           if line[:1] in "+-" and not line.startswith(("+++", "---"))
           and not line[1:].lstrip().startswith(CONFIG_KEYS)]
    return not bad, "config.py changes outside %s: %s" % (CONFIG_KEYS, bad)


def i3():
    changed = set(run("git", "diff", "--name-only", TEMPLATE, "--", "watch_chatbot/").stdout.split())
    changed |= set(run("git", "ls-files", "--others", "--exclude-standard", "watch_chatbot/").stdout.split())
    extra = sorted(changed - FIRMWARE_ALLOWED)
    return not extra, "firmware files outside FIRMWARE_ALLOWED: %s" % extra


def i4():
    r = run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".")
    return r.returncode == 0, (r.stderr or r.stdout)[-2000:]


def i5():
    r = run(sys.executable, "-m", "compileall", "-q", "PedidoPienso", "Recordatorios", "tests", "tools", "prevision.py")
    return r.returncode == 0, r.stdout[-2000:]


def main():
    failed = False
    for name, check in (("I1", i1), ("I2", i2), ("I3", i3), ("I4", i4), ("I5", i5)):
        ok, detail = check()
        print("ok   %s" % name if ok else "FAIL %s  %s" % (name, detail))
        failed |= not ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
