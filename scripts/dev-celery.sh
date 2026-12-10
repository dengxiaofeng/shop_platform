#!/usr/bin/env bash
# 定时任务队列：worker + beat（需 Redis，见 docker compose 或本机 6379）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"

if ! .venv/bin/python -c "import redis; r=redis.from_url('redis://127.0.0.1:6379/0'); r.ping()" 2>/dev/null; then
  echo "Redis 未响应 127.0.0.1:6379，请先启动 Redis（例如 docker compose up -d redis）"
  exit 1
fi

echo "启动 Celery worker（另开终端可单独跑 beat: celery -A app.worker beat）"
exec .venv/bin/celery -A app.worker worker --loglevel=info --concurrency=2