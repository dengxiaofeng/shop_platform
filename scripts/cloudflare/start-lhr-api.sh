#!/usr/bin/env bash
# localhost.run 公网转发 → 本地 Flask :5001（域名 *.app.lhr.life）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
URL_FILE="$ROOT/.cloudflare-api-url.txt"
LOG_FILE="$ROOT/.lhr-tunnel.log"
PID_FILE="$ROOT/.lhr-tunnel.pid"
LOCAL_PORT="${LOCAL_PORT:-5001}"

if ! curl -sf "http://127.0.0.1:${LOCAL_PORT}/api/v1/health" >/dev/null 2>&1; then
  echo "本地 API 未响应 :${LOCAL_PORT}，请先启动 backend（flask --app wsgi:app run --port ${LOCAL_PORT}）"
  exit 1
fi

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
  kill "$OLD_PID" 2>/dev/null || true
  fi
fi
pkill -f "ssh .* -R 80:localhost:${LOCAL_PORT} nokey@localhost.run" 2>/dev/null || true
sleep 1

: >"$LOG_FILE"
nohup ssh -T -n \
  -o StrictHostKeyChecking=accept-new \
  -o ServerAliveInterval=30 \
  -o ExitOnForwardFailure=yes \
  -R "80:localhost:${LOCAL_PORT}" \
  nokey@localhost.run >>"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"

PUBLIC=""
for _ in $(seq 1 30); do
  PUBLIC=$(grep -oE 'https://[a-z0-9]+\.app\.lhr\.life' "$LOG_FILE" | head -1 || true)
  if [[ -n "$PUBLIC" ]]; then
    break
  fi
  sleep 1
done

if [[ -z "$PUBLIC" ]]; then
  echo "未能从日志解析公网地址，请查看: $LOG_FILE"
  tail -20 "$LOG_FILE" || true
  exit 1
fi

echo "$PUBLIC" >"$URL_FILE"

cat <<EOF

公网 API（localhost.run）:
  ${PUBLIC}

eBay Auth Accepted URL:
  ${PUBLIC}/api/v1/platforms/ebay/oauth/callback

写入 backend/config.yml 并重启后端:
cloudflare_tunnel:
  public_api_url: ${PUBLIC}

隧道 PID: $(cat "$PID_FILE")  日志: ${LOG_FILE}
停止: kill \$(cat "$PID_FILE")

EOF