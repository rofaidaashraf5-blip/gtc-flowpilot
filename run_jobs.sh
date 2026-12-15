#!/usr/bin/env bash
# Run the scheduled jobs once (for cron) or loop in the foreground.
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
exec python -m flowpilot.jobs.scheduler "$@"
