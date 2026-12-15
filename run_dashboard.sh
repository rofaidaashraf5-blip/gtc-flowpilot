#!/usr/bin/env bash
# Start the Streamlit dashboard on http://127.0.0.1:8501. The API must be running.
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
exec streamlit run flowpilot/dashboard/app.py \
  --server.address 127.0.0.1 \
  --server.port "${FLOWPILOT_DASHBOARD_PORT:-8501}" \
  --server.headless true
