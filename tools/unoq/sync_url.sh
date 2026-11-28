#!/usr/bin/env bash
# Waits for the local ngrok tunnel and writes its URL into config.py,
# so app.py registers the right endpoint with Brain on start.
set -eu
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
PORT=$("$PY" -c "import config; print(config.LOCAL_PORT)")
for _ in $(seq 30); do
  URL=$(curl -s http://127.0.0.1:4040/api/tunnels | "$PY" -c "
import json, sys
for t in json.load(sys.stdin).get('tunnels', []):
    if t['public_url'].startswith('https') and t['config']['addr'].endswith(':$PORT'):
        print(t['public_url']); break" 2>/dev/null || true)
  [ -n "$URL" ] && break
  sleep 1
done
[ -n "$URL" ] || { echo "ngrok tunnel not found"; exit 1; }
sed -i "s#^PUBLIC_ENDPOINT_URL = .*#PUBLIC_ENDPOINT_URL = \"$URL/agent\"#" config.py
echo "Endpoint: $URL/agent"
