"""Scheduled jobs.

``--once`` runs every job immediately, which is what cron or an external
scheduler should call. Without ``--once`` the process loops and runs the daily
jobs once per day after 08:00 local time, and the weekly report on Monday after
09:00. Last-run state comes from the workflow run log, so a restart does not
double-send.
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any, Callable

from ..logging_setup import configure_logging, get_logger
from ..services.context import ServiceContext, build_context
from ..services.monitoring import (
    run_deadline_reminders,
    run_inactivity_detection,
    run_overdue_notices,
)
from ..services.reporting import generate_weekly_report
from ..timeutil import day_start_iso, local_today, now_utc, local_zone

LOGGER = get_logger("scheduler")

DAILY_START_HOUR = 8
WEEKLY_START_HOUR = 9
POLL_SECONDS = 900


def _has_run_today(ctx: ServiceContext, workflow: str) -> bool:
    started = day_start_iso(local_today())
    row = ctx.db.query_one(
        "SELECT COUNT(*) AS total FROM workflow_runs WHERE workflow = ? AND started_at >= ?",
        (workflow, started),
    )
    return bool(row and row["total"])


def run_daily(ctx: ServiceContext) -> dict[str, Any]:
    """Deadline reminders, overdue notices and inactivity detection."""
    return {
        "deadline_reminders": run_deadline_reminders(ctx),
        "overdue_notices": run_overdue_notices(ctx),
        "inactivity_detection": run_inactivity_detection(ctx),
    }


def run_weekly(ctx: ServiceContext) -> dict[str, Any]:
    """Generate and email the weekly management report."""
    report = generate_weekly_report(ctx)
    return {
        "report_code": report["report_code"],
        "email_state": report["email_state"],
        "applications_total": report["metrics"]["applications_total"],
    }


def run_all(ctx: ServiceContext) -> dict[str, Any]:
    return {"daily": run_daily(ctx), "weekly": run_weekly(ctx)}


def _due_daily() -> bool:
    local_now = now_utc().astimezone(local_zone())
    return local_now.hour >= DAILY_START_HOUR


def _due_weekly() -> bool:
    local_now = now_utc().astimezone(local_zone())
    return local_now.weekday() == 0 and local_now.hour >= WEEKLY_START_HOUR


def loop(ctx: ServiceContext, sleep: Callable[[float], None] = time.sleep) -> None:
    LOGGER.info("scheduler started")
    while True:
        try:
            if _due_daily() and not _has_run_today(ctx, "assignment_reminders"):
                LOGGER.info("running daily jobs")
                run_daily(ctx)
            if _due_weekly() and not _has_run_today(ctx, "weekly_report"):
                LOGGER.info("running weekly report")
                run_weekly(ctx)
        except Exception as exc:  # noqa: BLE001 - the scheduler must survive a bad cycle
            LOGGER.error("scheduler cycle failed error=%s", exc)
        sleep(POLL_SECONDS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the GTC FlowPilot scheduled jobs")
    parser.add_argument("--once", action="store_true", help="run every job once and exit")
    parser.add_argument("--daily", action="store_true", help="run only the daily jobs")
    parser.add_argument("--weekly", action="store_true", help="run only the weekly report")
    args = parser.parse_args(argv)

    configure_logging()
    ctx = build_context()
    if args.daily:
        print(run_daily(ctx))
        return 0
    if args.weekly:
        print(run_weekly(ctx))
        return 0
    if args.once:
        print(run_all(ctx))
        return 0
    loop(ctx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
