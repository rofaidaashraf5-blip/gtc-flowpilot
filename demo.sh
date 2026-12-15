#!/usr/bin/env bash
# One command: build the environment, seed the programme, run the whole scenario.
# Output is also written to docs/demo-run-output.txt.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "Creating .venv and installing dependencies (first run only)..."
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example"
fi
# shellcheck disable=SC1091
source .env

mkdir -p docs
export FLOWPILOT_LOG_LEVEL="${FLOWPILOT_LOG_LEVEL:-WARNING}"
python -m flowpilot.demo "$@" 2>&1 | tee docs/demo-run-output.txt
