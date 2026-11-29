#!/usr/bin/env bash
# Public URL registered with Brain: Cloudflare quick tunnel (no account). Some networks block
# *.ngrok-free.app; ngrok keeps running as the fallback (sync_url.sh uses it when this tunnel is down).
# ponytail: the free URL changes on every restart, so a new one restarts hackeps-app to re-register;
# a named tunnel (Cloudflare account + domain) would give a fixed URL.
OUT=${CF_URL_FILE:-$HOME/hackeps-data/cf_url.txt}
cd "$(dirname "$0")/../.."
rm -f "$OUT"
"$HOME/.local/bin/cloudflared" tunnel --no-autoupdate --url http://localhost:5050 2>&1 |
  while IFS= read -r line; do
    echo "$line"
    url=$(printf '%s' "$line" | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -1)
    [ -n "$url" ] || continue
    echo "$url" > "$OUT"
    grep -q "^PUBLIC_ENDPOINT_URL = \"$url/agent\"" config.py || systemctl --user restart hackeps-app
  done
rm -f "$OUT"
