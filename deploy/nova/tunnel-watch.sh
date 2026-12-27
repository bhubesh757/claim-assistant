#!/usr/bin/env bash
# Keeps the GitHub Pages web app pointed at the current Cloudflare quick-tunnel address.
# Runs from cron every 5 minutes. When the tunnel address changes, it updates the repo variable
# CLAIM_API_URL and re-runs the Pages workflow.
# Needs ~/.config/claimassist/github-token (0600): a fine-grained token for bhubesh757/claim-assistant only,
# with "Variables: read and write" and "Actions: read and write".
set -euo pipefail
REPO=bhubesh757/claim-assistant
STATE=~/.config/claimassist/tunnel-url
TOKEN_FILE=~/.config/claimassist/github-token

url=$(curl -fsS -m 5 http://127.0.0.1:20241/quicktunnel | python3 -c 'import sys,json; h=json.load(sys.stdin).get("hostname"); print(f"https://{h}" if h else "")') || exit 0
[ -n "$url" ] || exit 0
[ "$url" = "$(cat "$STATE" 2>/dev/null)" ] && exit 0
# Only switch once the new address actually serves the API.
curl -fsS -m 10 "$url/healthz" >/dev/null || exit 0
[ -r "$TOKEN_FILE" ] || { echo "$(date -Is) new tunnel $url but no token file" >&2; exit 1; }

hdr=(-H "Authorization: Bearer $(cat "$TOKEN_FILE")" -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28")
curl -fsS -m 20 -X PATCH "${hdr[@]}" "https://api.github.com/repos/$REPO/actions/variables/CLAIM_API_URL" \
  -d "{\"name\":\"CLAIM_API_URL\",\"value\":\"$url\"}" >/dev/null
curl -fsS -m 20 -X POST "${hdr[@]}" "https://api.github.com/repos/$REPO/actions/workflows/pages.yml/dispatches" \
  -d '{"ref":"main"}' >/dev/null
mkdir -p "$(dirname "$STATE")" && echo "$url" > "$STATE"
echo "$(date -Is) web app re-pointed to $url"
