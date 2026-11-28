#!/usr/bin/env bash
# Second public URL for the farmer's page via localhost.run (plain ssh, no account), for networks that
# block *.ngrok-free.app. ngrok stays the URL registered with Brain; this one is only for browsers.
# The free URL changes on every reconnect: the current one is written to $LHR_URL_FILE (the LAN dashboard shows it).
OUT=${LHR_URL_FILE:-$HOME/hackeps-data/lhr_url.txt}
rm -f "$OUT"
ssh -T -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -o ExitOnForwardFailure=yes -R 80:localhost:5050 nokey@localhost.run 2>&1 |
  while IFS= read -r line; do
    echo "$line"
    url=$(printf '%s' "$line" | grep -oE 'https://[a-z0-9.-]+\.lhr\.life' | head -1)
    [ -n "$url" ] && echo "$url/granja" > "$OUT"
  done
