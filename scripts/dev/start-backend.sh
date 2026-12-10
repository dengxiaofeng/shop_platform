#!/usr/bin/env bash
# 本机开发：启动 Flask API（:5001），日志与 PID 写在仓库根目录 .dev/
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
BACKEND="$ROOT/backend"
DEV_DIR="$ROOT/.dev"
PID_FILE="$DEV_DIR/backend-api.pid"
LOG_FILE="$DEV_DIR/backend-api.log"

mkdir -p "$DEV_DIR"

if [[ -f "$PID_FILE" ]]; then
  old_pid="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "${old_pid:-}" ]] && kill -0 "$old_pid" 2>/dev/null; then
  echo "停止旧进程 $old_pid"
  kill "$old_pid" 2>/dev/null || true
  sleep 1
  kill -9 "$old_pid" 2>/dev/null || true
  fi
fi

# 释放 5001（仅本项目的 flask）
pkill -f "$BACKEND/.venv/bin/flask --app wsgi run --port 5001" 2>/dev/null || true
sleep 1

cd "$BACKEND"
export FLASK_DEBUG=0
export FLASK_RUN_RELOAD=0
nohup .venv/bin/flask --app wsgi run --host 127.0.0.1 --port 5001 --no-reload \
  >>"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"
disown 2>/dev/null || true

sleep 2
if curl -sf "http://127.0.0.1:5001/api/v1/health" >/dev/null; then
  echo "后端已启动 http://127.0.0.1:5001 pid=$(cat "${PID_FILE}") log=${LOG_FILE}"
else
  echo "后端启动失败，查看 ${LOG_FILE}" >&2
  tail -20 "$LOG_FILE" >&2 || true
  exit 1
fi