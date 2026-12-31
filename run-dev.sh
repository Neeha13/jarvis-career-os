#!/usr/bin/env bash
# Start the FastAPI backend (port 8000) and Next.js frontend (port 3000) together.
# Ctrl+C stops both. Override ports if they are taken:
#   BACKEND_PORT=8010 FRONTEND_PORT=3010 ./run-dev.sh
set -e
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"
ROOT="$(cd "$(dirname "$0")" && pwd)"

[ -f "$ROOT/.env" ] || { cp "$ROOT/.env.example" "$ROOT/.env"; echo "Created .env from .env.example"; }

if [ ! -x "$ROOT/backend/.venv/bin/uvicorn" ]; then
  python3 -m venv "$ROOT/backend/.venv"
  "$ROOT/backend/.venv/bin/pip" install -r "$ROOT/backend/requirements.txt"
fi
[ -d "$ROOT/frontend/node_modules" ] || (cd "$ROOT/frontend" && npm install)

trap 'kill 0' EXIT
(cd "$ROOT/backend" && API_CORS_ORIGINS="http://localhost:$FRONTEND_PORT" .venv/bin/uvicorn app.main:app --reload --port "$BACKEND_PORT") &
(cd "$ROOT/frontend" && NEXT_PUBLIC_API_URL="http://localhost:$BACKEND_PORT" npm run dev -- -H localhost -p "$FRONTEND_PORT") &
wait
