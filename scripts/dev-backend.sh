#!/usr/bin/env bash
# 本地 API（默认 5001），供前端 Next 代理 /api/v1
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"

PORT="${PORT:-5001}"
exec .venv/bin/flask --app wsgi:app run \
  --host 127.0.0.1 \
  --port "$PORT" \
  --reload \
  --no-debugger