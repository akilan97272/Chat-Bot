#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${APP_PASSWORD:?Set APP_PASSWORD first}"
curl -fsS "${OLLAMA_URL:-http://127.0.0.1:11434}/api/tags" >/dev/null || { echo "Ollama is unreachable"; exit 1; }
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt
(cd frontend && npm install && npm run build)
exec .venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port "${PORT:-8000}"
