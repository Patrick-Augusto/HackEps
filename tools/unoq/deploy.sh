#!/usr/bin/env bash
# Deploys a git bundle of main on the UNO Q, with a progress bar on the LED matrix (leds.py --progress).
# Usage on the board: tools/unoq/deploy.sh /tmp/main.bundle
#   (from the laptop: git bundle create b origin/main && adb push b /tmp/main.bundle && adb shell ...)
# Tests run before any restart: if anything fails, the code goes back to the previous commit, the running
# server is never touched and the matrix shows the error X. The tunnels (cf, ngrok, lhr) are not restarted (its URL would change).
set -euo pipefail
BUNDLE=${1:?usage: deploy.sh /path/to/main.bundle}
cd "$HOME/hackeps"
export PATH="$HOME/.local/node/bin:$PATH" XDG_RUNTIME_DIR="/run/user/$(id -u)"
PY=.venv/bin/python
LOCK="$HOME/hackeps-data/deploying"
PREV=$(git rev-parse HEAD)

step() { echo "[$1%] $2"; $PY tools/unoq/leds.py --progress "$1" || true; }
fail() {
  echo "DEPLOY FAILED: $1 (back to ${PREV:0:7})"
  git reset -q --hard "$PREV" && cp /tmp/config.py.bak config.py || true
  $PY tools/unoq/leds.py --mode 5 || true
  rm -f "$LOCK"
  exit 1
}
trap 'fail "line $LINENO"' ERR

touch "$LOCK"   # from here the server leaves the lights to us
step 5 "Guardando config.py (URL pública)"
cp config.py /tmp/config.py.bak
step 15 "Trayendo el bundle"
git fetch -q "$BUNDLE" refs/remotes/origin/main
step 25 "Aplicando $(git rev-parse --short FETCH_HEAD)"
git reset -q --hard FETCH_HEAD
cp /tmp/config.py.bak config.py
step 35 "Instalando dependencias del BI"
(cd tools/unoq/bi && npm ci --no-audit --no-fund --loglevel=error)
step 60 "Compilando el BI"
(cd tools/unoq/bi && npm run build --silent >/dev/null)
step 72 "Tests"
$PY -m unittest discover -s tests -t . 2>&1 | tail -3
step 85 "Reiniciando servicios"
cp tools/unoq/*.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now hackeps-cf   # no-op when already running (a restart would change its URL)
systemctl --user restart hackeps-app hackeps-dash hackeps-collector
step 92 "Comprobando /health y /granja/"
for _ in $(seq 1 20); do
  curl -sf localhost:5050/health >/dev/null && curl -sf localhost:5050/granja/ >/dev/null && break
  sleep 1
done
curl -sf localhost:5050/health >/dev/null || fail "health check"
trap - ERR
step 100 "Listo: $(git log --oneline -1)"
sleep 4
rm -f "$LOCK"
$PY tools/unoq/leds.py --mode 0 || true   # back to the live state (idle heart)
