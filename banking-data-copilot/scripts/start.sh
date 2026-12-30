#!/usr/bin/env bash
# Install what is missing, build the web app, and serve everything on http://localhost:8000 (set PORT to change it).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Python 3.12 or newer is needed (set PYTHON to choose one)."; exit 1; }
command -v npm >/dev/null || { echo "Node.js 22 or newer is needed."; exit 1; }
[ -d backend/.venv ] || "$PY" -m venv backend/.venv
backend/.venv/bin/python -c 'import fastapi, langgraph, shap' 2>/dev/null || backend/.venv/bin/python -m pip install -q -r requirements.txt
[ -d frontend/node_modules ] || (cd frontend && npm ci --no-audit --no-fund)
(cd frontend && npm run build)
cd backend
exec .venv/bin/python -m uvicorn app.main:app --port "${PORT:-8000}"
