#!/usr/bin/env bash
# Writes the public URL into config.py so app.py registers the right endpoint with Brain on start:
# the Cloudflare tunnel's (cf.sh) when hackeps-cf is running, else the local ngrok tunnel's.
set -eu
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
PORT=$("$PY" -c "import config; print(config.LOCAL_PORT)")
CF=${CF_URL_FILE:-$HOME/hackeps-data/cf_url.txt}
URL=""
if systemctl --user is-active --quiet hackeps-cf; then
  for _ in $(seq 20); do [ -s "$CF" ] && URL=$(cat "$CF") && break; sleep 1; done
fi
for _ in $(seq 30); do
  [ -n "$URL" ] && break
  URL=$(curl -s http://127.0.0.1:4040/api/tunnels | "$PY" -c "
import json, sys
for t in json.load(sys.stdin).get('tunnels', []):
    if t['public_url'].startswith('https') and t['config']['addr'].endswith(':$PORT'):
        print(t['public_url']); break" 2>/dev/null || true)
  [ -n "$URL" ] && break
  sleep 1
done
[ -n "$URL" ] || { echo "no tunnel found (cloudflare or ngrok)"; exit 1; }
sed -i "s#^PUBLIC_ENDPOINT_URL = .*#PUBLIC_ENDPOINT_URL = \"$URL/agent\"#" config.py
echo "Endpoint: $URL/agent"
