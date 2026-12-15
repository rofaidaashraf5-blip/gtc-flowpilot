#!/usr/bin/env bash
# Run the pytest suite against a temporary database.
set -euo pipefail
cd "$(dirname "$0")"
if [ -d .venv ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
exec python -m pytest tests -v "$@"
