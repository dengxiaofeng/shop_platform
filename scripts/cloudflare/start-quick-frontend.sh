#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
URL_FILE="$ROOT/.cloudflare-frontend-url.txt"
LOG_FILE="$ROOT/.cloudflare-frontend-tunnel.log"
LOCAL_WEB="${LOCAL_WEB:-http://127.0.0.1:3000}"

CLOUDFLARED=""
if command -v cloudflared >/dev/null 2>&1; then
  CLOUDFLARED="$(command -v cloudflared)"
elif [[ -x "$ROOT/tools/bin/cloudflared" ]]; then
  CLOUDFLARED="$ROOT/tools/bin/cloudflared"
else
  echo "未找到 cloudflared。可执行: brew install cloudflared"
  exit 1
fi

pkill -f "cloudflared tunnel --url ${LOCAL_WEB}" 2>/dev/null || true
sleep 1

"$CLOUDFLARED" tunnel --url "${LOCAL_WEB}" >"$LOG_FILE" 2>&1 &
echo $! >"$ROOT/.cloudflare-frontend-tunnel.pid"

PUBLIC=""
for _ in $(seq 1 45); do
  PUBLIC=$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$LOG_FILE" | head -1 || true)
  [[ -n "$PUBLIC" ]] && break
  sleep 1
done

if [[ -z "$PUBLIC" ]]; then
  echo "未能解析公网地址，查看 $LOG_FILE"
  exit 1
fi

echo "$PUBLIC" >"$URL_FILE"
echo "前端公网: $PUBLIC"
echo "可在 backend/config.yml 设置 ebay.oauth_success_redirect: ${PUBLIC}/platforms"