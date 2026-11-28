#!/usr/bin/env bash
# Demo server (BLUEPRINT S01) for the macOS laptop that owns raton4.
#   - keeps the Mac awake while it runs (caffeinate)
#   - reuses the running ngrok tunnel, or starts one on LOCAL_PORT
#   - writes the current ngrok URL into config.py (app.py registers it with Brain on start)
#   - restarts app.py if it crashes
# Usage: tools/demo_server.sh      (Ctrl+C stops everything it started)
set -u
cd "$(dirname "$0")/.."

PY=.venv/bin/python
[ -x "$PY" ] || { echo "Falta o venv: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
PORT=$("$PY" -c "import config; print(config.LOCAL_PORT)")

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Porta $PORT ocupada (outro app.py?). Pare-o antes:"; lsof -nP -iTCP:"$PORT" -sTCP:LISTEN; exit 1
fi

caffeinate -dims -w $$ &

tunnel_url() {
  curl -s http://127.0.0.1:4040/api/tunnels | "$PY" -c "
import json, sys
for t in json.load(sys.stdin).get('tunnels', []):
    if t['public_url'].startswith('https') and t['config']['addr'].endswith(':$PORT'):
        print(t['public_url']); break" 2>/dev/null
}

URL=$(tunnel_url)
if [ -z "$URL" ]; then
  echo "Abrindo ngrok na porta $PORT..."
  ngrok http "$PORT" --log=stdout > ngrok.log 2>&1 &
  NGROK_PID=$!
  trap 'kill $NGROK_PID 2>/dev/null' EXIT
  for _ in 1 2 3 4 5 6 7 8 9 10; do sleep 1; URL=$(tunnel_url); [ -n "$URL" ] && break; done
fi
[ -n "$URL" ] || { echo "Nao consegui a URL do ngrok (veja ngrok.log)"; exit 1; }

sed -i '' "s#^PUBLIC_ENDPOINT_URL = .*#PUBLIC_ENDPOINT_URL = \"$URL/agent\"#" config.py
echo "Endpoint: $URL/agent"

while true; do
  "$PY" app.py
  echo "app.py parou ($(date +%H:%M:%S)); reiniciando em 3s. Ctrl+C para sair."
  sleep 3
done
