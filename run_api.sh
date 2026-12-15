#!/usr/bin/env bash
# Start the FastAPI service on http://127.0.0.1:8000 (interactive docs at /docs).
set -euo pipefail
cd "$(dirname "$0")"
if [ -d .venv ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
if [ -f .env ]; then
  # shellcheck disable=SC1091
  source .env
fi
exec uvicorn flowpilot.api.app:app --host 127.0.0.1 --port "${FLOWPILOT_API_PORT:-8000}"
