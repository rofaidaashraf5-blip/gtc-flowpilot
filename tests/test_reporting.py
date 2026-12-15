"""Metrics calculation, weekly report generation and adapter retries."""

from __future__ import annotations

from datetime import timedelta

import pytest

from flowpilot.adapters.email_mock import MockEmailSender
from flowpilot.domain import METRIC_KEYS
from flowpilot.models import (
    AssignmentCreate,
    AssignmentSubmission,
    AttendanceCreate,
    StatusChangeRequest,
)
from flowpilot.services.applications import submit_application
from flowpilot.services.context import build_context
from flowpilot.services.monitoring import (
    create_assignment,
    enrol_student,
    record_attendance,
    record_submission,
)
from flowpilot.services.reporting import compute_weekly_metrics, generate_weekly_report, list_reports
from flowpilot.services.status import change_status
from flowpilot.timeutil import local_today, week_bounds
from tests.conftest import application_payload


def _accept(ctx, application_id: str) -> None:
    for target in ("under_review", "shortlisted", "interview_scheduled", "accepted"):
        change_status(
            ctx,
            application_id,
            StatusChangeRequest(to_status=target, actor="Layla Hassan", note=f"Human step {target}"),
            actor_role="reviewer",
        )


@pytest.fixture()
def small_programme(ctx):
    """Two accepted applicants (one enrolled), one submitted, one rejected."""
    accepted_one = submit_application(
        ctx, application_payload(email="one@example.com", track="ai_automation")
    )["application_id"]
    accepted_two = submit_application(
        ctx, application_payload(email="two@example.com", track="web_development")
    )["application_id"]
    submit_application(ctx, application_payload(email="three@example.com", track="data_analytics"))
    rejected = submit_application(
        ctx, application_payload(email="four@example.com", track="ai_automation")
    )["application_id"]

    _accept(ctx, accepted_one)
    _accept(ctx, accepted_two)
    change_status(
        ctx,
        rejected,
        StatusChangeRequest(to_status="rejected", actor="Layla Hassan", note="Not a fit yet."),
        actor_role="reviewer",
    )

    student_id = enrol_student(ctx, accepted_one, "GTC-2026-Cohort-Test")["student_id"]
    today = local_today()
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=(today - timedelta(days=5)).isoformat(),
            session_topic="One",
            state="present",
        ),
    )
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=(today - timedelta(days=4)).isoformat(),
            session_topic="Two",
            state="present",
        ),
    )
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=(today - timedelta(days=3)).isoformat(),
            session_topic="Three",
            state="absent",
        ),
    )
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="A1",
            title="Graded",
            due_date=(today - timedelta(days=4)).isoformat(),
        ),
    )
    record_submission(
        ctx, AssignmentSubmission(student_id=student_id, assignment_code="A1", grade=80.0)
    )
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="A2",
            title="Missed",
            due_date=(today - timedelta(days=1)).isoformat(),
        ),
    )
    return {"student_id": student_id, "accepted": accepted_one}


def test_metrics_match_a_known_dataset(ctx, small_programme) -> None:
    metrics = compute_weekly_metrics(ctx)
    assert set(METRIC_KEYS).issubset(metrics.keys())
    assert metrics["applications_total"] == 4
    assert metrics["applications_by_track"] == {
        "ai_automation": 2,
        "data_analytics": 1,
        "web_development": 1,
    }
    assert metrics["applications_by_status"]["accepted"] == 2
    assert metrics["applications_by_status"]["rejected"] == 1
    assert metrics["applications_by_status"]["submitted"] == 1
    assert metrics["review_backlog"] == 1
    assert metrics["shortlisted_total"] == 2
    assert metrics["shortlist_rate"] == 0.5
    assert metrics["accepted_total"] == 2
    assert metrics["acceptance_rate"] == 0.5
    assert metrics["students_active"] == 1
    assert metrics["students_inactive"] == 0
    assert metrics["attendance_rate"] == 0.667
    assert metrics["assignment_submission_rate"] == 0.5
    assert metrics["assignments_overdue"] == 1
    assert metrics["average_progress_percent"] == 61.8
    assert metrics["workflow_failures_this_week"] == 0
    assert metrics["emails_sent_this_week"] > 0


def test_week_bounds_start_on_monday() -> None:
    start, end = week_bounds()
    assert start.weekday() == 0
    assert (end - start).days == 6


def test_report_is_stored_emailed_and_readable(ctx, small_programme) -> None:
    report = generate_weekly_report(ctx)
    assert report["report_code"].startswith("GTC-WR-")
    assert report["email_state"] == "sent"
    assert "applications" in report["summary"].lower()
    assert str(report["metrics"]["applications_total"]) in report["summary"]

    stored = list_reports(ctx)
    assert stored and stored[0]["report_code"] == report["report_code"]
    assert stored[0]["metrics"]["applications_total"] == 4

    email_row = ctx.db.query_one(
        "SELECT subject, body, state FROM emails WHERE template_key = 'weekly_report'"
    )
    assert email_row["state"] == "sent"
    assert report["report_code"] in email_row["body"] or "operations report" in email_row["subject"]


def test_report_regeneration_updates_in_place(ctx, small_programme) -> None:
    first = generate_weekly_report(ctx)
    second = generate_weekly_report(ctx)
    assert first["report_code"] == second["report_code"]
    assert ctx.db.scalar("SELECT COUNT(*) FROM reports") == 1


def test_email_adapter_retries_then_succeeds(settings, database) -> None:
    flaky = MockEmailSender(settings.outbox_dir, attempts=3, base_delay=0, fail_times=2)
    ctx = build_context(settings=settings, db=database, email=flaky)
    result = submit_application(ctx, application_payload(email="retry@example.com"))
    assert result["confirmation_email"] == "sent"
    row = ctx.db.query_one(
        "SELECT attempts, state FROM emails WHERE application_id = ?",
        (result["application_id"],),
    )
    assert row["attempts"] == 3
    assert row["state"] == "sent"


def test_email_adapter_failure_is_logged(settings, database) -> None:
    broken = MockEmailSender(settings.outbox_dir, attempts=2, base_delay=0, fail_times=10)
    ctx = build_context(settings=settings, db=database, email=broken)
    result = submit_application(ctx, application_payload(email="broken@example.com"))
    assert result["confirmation_email"] == "failed"
    row = ctx.db.query_one(
        "SELECT attempts, state, error FROM emails WHERE application_id = ?",
        (result["application_id"],),
    )
    assert row["state"] == "failed"
    assert row["attempts"] == 2
    assert row["error"]
    failures = ctx.db.scalar(
        "SELECT COUNT(*) FROM workflow_runs WHERE state = 'failed' AND workflow = 'email_delivery'"
    )
    assert failures == 1
