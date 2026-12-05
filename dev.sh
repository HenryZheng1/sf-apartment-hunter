#!/usr/bin/env bash
# Start the backend on :8000 and the frontend on :5173. Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "[dev] creating .venv"
  if command -v uv >/dev/null; then uv venv --python 3.11 .venv && uv pip install -q -p .venv/bin/python -r backend/requirements.txt
  else python3.11 -m venv .venv && .venv/bin/pip install -q -r backend/requirements.txt; fi
fi
[ -f .env ] || cp .env.example .env
[ -f frontend/.env ] || cp frontend/.env.example frontend/.env
[ -d frontend/node_modules ] || (cd frontend && npm install)
# No real data yet? Build the fixture database so the app works out of the box.
if [ ! -f data/app.db ] && [ ! -f data/test.db ]; then .venv/bin/python -m data.scripts.build_db --fixture >/dev/null; fi

.venv/bin/uvicorn backend.app:app --port 8000 --reload --reload-dir backend &
BACK=$!
(cd frontend && npm run dev -- --port 5173 --strictPort) &
FRONT=$!
trap 'kill $BACK $FRONT 2>/dev/null' EXIT INT TERM
wait
