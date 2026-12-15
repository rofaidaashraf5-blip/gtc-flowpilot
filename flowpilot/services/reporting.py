"""Weekly management reporting: metrics, narrative, storage and delivery."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, timedelta
from typing import Any

from ..adapters.base import EmailMessage
from ..domain import METRIC_KEYS, STATUSES, TRACKS
from ..logging_setup import get_logger
from ..timeutil import day_start_iso, now_iso, week_bounds
from .analysis import analysis_counts
from .audit import workflow_run
from .communication import render, send_email
from .context import ServiceContext
from .monitoring import inactive_students, student_overview
from .errors import NotFound

LOGGER = get_logger("reporting")


def _rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round(numerator / denominator, 3)


def compute_weekly_metrics(ctx: ServiceContext, week_start: date | None = None) -> dict[str, Any]:
    """Compute every metric the weekly report carries."""
    start, end = week_bounds(week_start)
    window_start = day_start_iso(start)
    window_end = day_start_iso(end + timedelta(days=1))

    total = int(ctx.db.scalar("SELECT COUNT(*) FROM applications") or 0)
    new_this_week = int(
        ctx.db.scalar(
            "SELECT COUNT(*) FROM applications WHERE created_at >= ? AND created_at < ?",
            (window_start, window_end),
        )
        or 0
    )

    by_track = {code: 0 for code in TRACKS}
    for row in ctx.db.query(
        "SELECT track, COUNT(*) AS total FROM applications GROUP BY track"
    ):
        by_track[row["track"]] = row["total"]

    by_status = {status: 0 for status in STATUSES}
    for row in ctx.db.query(
        "SELECT status, COUNT(*) AS total FROM applications GROUP BY status"
    ):
        by_status[row["status"]] = row["total"]

    backlog = by_status["submitted"] + by_status["under_review"]
    shortlisted = by_status["shortlisted"] + by_status["interview_scheduled"] + by_status["accepted"]
    accepted = by_status["accepted"]
    rejected = by_status["rejected"]

    skills: Counter[str] = Counter()
    for row in ctx.db.query("SELECT technical_skills FROM application_analysis"):
        for skill in json.loads(row["technical_skills"]):
            skills[skill] += 1
    top_skills = [
        {"skill": skill, "applications": count} for skill, count in skills.most_common(5)
    ]

    students = student_overview(ctx)
    active = [student for student in students if student["status"] == "active"]
    inactive = inactive_students(ctx)

    attendance_rows = ctx.db.query("SELECT state FROM attendance")
    attendance_total = len(attendance_rows)
    attendance_present = sum(1 for row in attendance_rows if row["state"] == "present")

    assignments = ctx.db.query("SELECT due_date, submitted_at FROM assignments")
    assignments_total = len(assignments)
    assignments_submitted = sum(1 for row in assignments if row["submitted_at"])
    today = date.today().isoformat()
    assignments_overdue = sum(
        1 for row in assignments if not row["submitted_at"] and row["due_date"] < today
    )

    average_progress = (
        round(sum(student["progress_percent"] for student in students) / len(students), 1)
        if students
        else 0.0
    )

    emails_sent = int(
        ctx.db.scalar(
            "SELECT COUNT(*) FROM emails WHERE state = 'sent' AND created_at >= ? "
            "AND created_at < ?",
            (window_start, window_end),
        )
        or 0
    )
    failures = int(
        ctx.db.scalar(
            "SELECT COUNT(*) FROM workflow_runs WHERE state = 'failed' AND started_at >= ? "
            "AND started_at < ?",
            (window_start, window_end),
        )
        or 0
    )

    metrics: dict[str, Any] = {
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "applications_total": total,
        "applications_new_this_week": new_this_week,
        "applications_by_track": by_track,
        "applications_by_status": by_status,
        "review_backlog": backlog,
        "shortlisted_total": shortlisted,
        "shortlist_rate": _rate(shortlisted, total),
        "accepted_total": accepted,
        "acceptance_rate": _rate(accepted, total),
        "rejected_total": rejected,
        "ai_recommendation_mix": analysis_counts(ctx),
        "top_skills_detected": top_skills,
        "students_active": len(active),
        "students_inactive": len(inactive),
        "attendance_rate": _rate(attendance_present, attendance_total),
        "assignment_submission_rate": _rate(assignments_submitted, assignments_total),
        "assignments_overdue": assignments_overdue,
        "average_progress_percent": average_progress,
        "emails_sent_this_week": emails_sent,
        "workflow_failures_this_week": failures,
    }
    missing = [key for key in METRIC_KEYS if key not in metrics]
    if missing:
        raise RuntimeError(f"metrics missing: {', '.join(missing)}")
    return metrics


def generate_weekly_report(
    ctx: ServiceContext,
    *,
    week_start: date | None = None,
    email_to: str | None = None,
    send: bool = True,
) -> dict[str, Any]:
    """Compute metrics, write the narrative, store the report and email it."""
    metrics = compute_weekly_metrics(ctx, week_start)
    report_code = f"GTC-WR-{metrics['week_start']}"
    recipient = email_to or ctx.settings.report_recipient

    with workflow_run(ctx, "weekly_report") as run:
        summary = ctx.ai.summarize_report(metrics)
        created_at = now_iso()
        existing = ctx.db.query_one("SELECT id FROM reports WHERE report_code = ?", (report_code,))
        if existing is None:
            ctx.db.execute(
                "INSERT INTO reports (report_code, week_start, week_end, metrics, summary, provider, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    report_code,
                    metrics["week_start"],
                    metrics["week_end"],
                    json.dumps(metrics),
                    summary,
                    ctx.ai.provider_name,
                    created_at,
                ),
            )
        else:
            ctx.db.execute(
                "UPDATE reports SET metrics = ?, summary = ?, provider = ?, created_at = ? "
                "WHERE report_code = ?",
                (json.dumps(metrics), summary, ctx.ai.provider_name, created_at, report_code),
            )
        run.add_items()
        run.detail(report_code=report_code, provider=ctx.ai.provider_name)

        ctx.sheets.mirror_report(
            {
                "report_code": report_code,
                "week_start": metrics["week_start"],
                "week_end": metrics["week_end"],
                "applications_total": metrics["applications_total"],
                "applications_new_this_week": metrics["applications_new_this_week"],
                "shortlist_rate": metrics["shortlist_rate"],
                "acceptance_rate": metrics["acceptance_rate"],
                "attendance_rate": metrics["attendance_rate"],
                "assignment_submission_rate": metrics["assignment_submission_rate"],
                "created_at": created_at,
            }
        )

        email_state = "not_sent"
        if send:
            subject, body = render(
                "weekly_report",
                {
                    "week_start": metrics["week_start"],
                    "week_end": metrics["week_end"],
                    "summary": summary,
                    "applications_total": metrics["applications_total"],
                    "applications_new_this_week": metrics["applications_new_this_week"],
                    "shortlist_rate": f"{metrics['shortlist_rate']:.0%}",
                    "acceptance_rate": f"{metrics['acceptance_rate']:.0%}",
                    "attendance_rate": f"{metrics['attendance_rate']:.0%}",
                    "assignment_submission_rate": f"{metrics['assignment_submission_rate']:.0%}",
                    "students_inactive": metrics["students_inactive"],
                },
            )
            outcome = send_email(
                ctx,
                EmailMessage(
                    to=recipient,
                    subject=subject,
                    body=body,
                    template_key="weekly_report",
                    dedupe_key=report_code,
                    meta={"report_code": report_code},
                ),
            )
            email_state = outcome.state
            ctx.db.execute(
                "UPDATE reports SET emailed_to = ?, email_state = ? WHERE report_code = ?",
                (recipient, email_state, report_code),
            )
            run.detail(email_state=email_state, recipient_domain=recipient.split("@")[-1])

    LOGGER.info(
        "weekly report generated report_code=%s applications=%s email_state=%s",
        report_code,
        metrics["applications_total"],
        email_state,
    )
    return {
        "report_code": report_code,
        "week_start": metrics["week_start"],
        "week_end": metrics["week_end"],
        "metrics": metrics,
        "summary": summary,
        "provider": ctx.ai.provider_name,
        "email_state": email_state,
        "emailed_to": recipient,
        "created_at": created_at,
    }


def _report_from_row(row) -> dict[str, Any]:
    record = dict(row)
    return {
        "report_code": record["report_code"],
        "week_start": record["week_start"],
        "week_end": record["week_end"],
        "metrics": json.loads(record["metrics"]),
        "summary": record["summary"],
        "provider": record["provider"],
        "created_at": record["created_at"],
        "emailed_to": record["emailed_to"],
        "email_state": record["email_state"],
    }


def list_reports(ctx: ServiceContext, limit: int = 20) -> list[dict[str, Any]]:
    rows = ctx.db.query(
        "SELECT * FROM reports ORDER BY week_start DESC LIMIT ?", (max(1, limit),)
    )
    return [_report_from_row(row) for row in rows]


def get_report(ctx: ServiceContext, report_code: str) -> dict[str, Any]:
    row = ctx.db.query_one("SELECT * FROM reports WHERE report_code = ?", (report_code,))
    if row is None:
        raise NotFound("report", report_code)
    return _report_from_row(row)
