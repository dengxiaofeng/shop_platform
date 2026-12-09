#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
URL_FILE="$ROOT/.cloudflare-api-url.txt"
LOG_FILE="$ROOT/.cloudflare-api-tunnel.log"
LOCAL_API="${LOCAL_API:-http://127.0.0.1:5000}"

CLOUDFLARED=""
if command -v cloudflared >/dev/null 2>&1; then
  CLOUDFLARED="$(command -v cloudflared)"
elif [[ -x "$ROOT/tools/bin/cloudflared" ]]; then
  CLOUDFLARED="$ROOT/tools/bin/cloudflared"
else
  echo "未找到 cloudflared。可执行: brew install cloudflared"
  echo "或下载二进制到: $ROOT/tools/bin/cloudflared"
  exit 1
fi

if ! curl -sf "${LOCAL_API}/api/v1/health" >/dev/null 2>&1; then
  echo "本地 API 未响应 ${LOCAL_API}/api/v1/health ，请先启动后端（默认 5000 端口）。"
  exit 1
fi

if [[ -f "$URL_FILE" ]]; then
  EXISTING="$(tr -d '[:space:]' <"$URL_FILE")"
  if [[ -n "$EXISTING" ]] && curl -sf "${EXISTING}/api/v1/health" >/dev/null 2>&1; then
    cat <<EOF
已有可用 Quick Tunnel，无需重建:
  ${EXISTING}

eBay Auth accepted URL:
  ${EXISTING}/api/v1/platforms/ebay/oauth/callback
EOF
    exit 0
  fi
fi

pkill -f "cloudflared tunnel --url ${LOCAL_API}" 2>/dev/null || true
sleep 1

echo "正在创建 Cloudflare Quick Tunnel → ${LOCAL_API}"
"$CLOUDFLARED" tunnel --url "${LOCAL_API}" >"$LOG_FILE" 2>&1 &
TUN_PID=$!
echo $TUN_PID >"$ROOT/.cloudflare-api-tunnel.pid"

PUBLIC=""
for _ in $(seq 1 45); do
  PUBLIC=$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$LOG_FILE" | head -1 || true)
  if [[ -n "$PUBLIC" ]]; then
    break
  fi
  sleep 1
done

if [[ -z "$PUBLIC" ]]; then
  if grep -qE '429|error code: 1015|Too Many Requests' "$LOG_FILE" 2>/dev/null; then
    echo "Cloudflare Quick Tunnel 请求过于频繁（429），请等待 10–30 分钟后再运行本脚本，"
    echo "或登录 Cloudflare 账号使用命名隧道（见 scripts/cloudflare/README.md 方式二）。"
  else
    echo "未能从 tunnel 日志解析公网地址，请查看: $LOG_FILE"
  fi
  kill "$TUN_PID" 2>/dev/null || true
  exit 1
fi

echo "$PUBLIC" >"$URL_FILE"

cat <<EOF

公网 API 已就绪:
  $PUBLIC

eBay Auth accepted URL:
  ${PUBLIC}/api/v1/platforms/ebay/oauth/callback

写入 backend/config.yml:
cloudflare_tunnel:
  public_api_url: ${PUBLIC}

隧道 PID: ${TUN_PID} (日志: ${LOG_FILE})
停止: kill $(cat ${ROOT}/.cloudflare-api-tunnel.pid)

EOF