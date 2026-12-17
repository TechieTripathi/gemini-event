#!/usr/bin/env bash
# Start Shadow for development: backend on :8787, frontend on :5173.
#   ./run.sh          laptop (open http://localhost:5173)
#   ./run.sh phone    also serve HTTPS on your network so a phone camera works
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -f .env ] || ! grep -q '^GEMINI_API_KEY=.\+' .env; then
  echo "Put your key in .env first:  cp .env.example .env  and set GEMINI_API_KEY" >&2
  exit 1
fi
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -r backend/requirements-dev.txt; }
[ -d frontend/node_modules ] || (cd frontend && npm install)

PORT="${SHADOW_API_PORT:-8787}"
(cd backend && exec ../.venv/bin/python -m uvicorn app.main:app --port "$PORT" --reload) &
BACKEND=$!
trap 'kill $BACKEND 2>/dev/null' EXIT

cd frontend
if [ "${1:-}" = "phone" ]; then
  SHADOW_API_PORT="$PORT" npm run dev:https
else
  SHADOW_API_PORT="$PORT" npm run dev
fi
