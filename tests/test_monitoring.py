"""Monitoring: enrolment, attendance, assignments, scheduled jobs."""

from __future__ import annotations

from datetime import timedelta

import pytest

from flowpilot.models import (
    AssignmentCreate,
    AssignmentSubmission,
    AttendanceCreate,
    StatusChangeRequest,
)
from flowpilot.services.applications import submit_application
from flowpilot.services.errors import RuleViolation
from flowpilot.services.monitoring import (
    create_assignment,
    enrol_student,
    inactive_students,
    record_attendance,
    record_submission,
    run_deadline_reminders,
    run_inactivity_detection,
    run_overdue_notices,
    student_progress,
)
from flowpilot.services.status import change_status
from flowpilot.timeutil import iso, local_today, now_utc
from tests.conftest import application_payload


def _accepted_application(ctx, email: str = "student@example.com") -> str:
    submission = submit_application(ctx, application_payload(email=email))
    application_id = submission["application_id"]
    for target in ("under_review", "shortlisted", "interview_scheduled", "accepted"):
        change_status(
            ctx,
            application_id,
            StatusChangeRequest(to_status=target, actor="Layla Hassan", note=f"Human step {target}"),
            actor_role="reviewer",
        )
    return application_id


def _student(ctx, email: str = "student@example.com") -> str:
    application_id = _accepted_application(ctx, email)
    return enrol_student(ctx, application_id, "GTC-2026-Cohort-Test")["student_id"]


def test_enrolment_requires_an_accepted_application(ctx, submitted) -> None:
    with pytest.raises(RuleViolation):
        enrol_student(ctx, submitted["application_id"], "GTC-2026-Cohort-Test")


def test_enrolment_is_unique_per_application(ctx) -> None:
    application_id = _accepted_application(ctx)
    enrol_student(ctx, application_id, "GTC-2026-Cohort-Test")
    with pytest.raises(RuleViolation):
        enrol_student(ctx, application_id, "GTC-2026-Cohort-Test")


def test_progress_uses_attendance_submissions_and_grades(ctx) -> None:
    student_id = _student(ctx)
    today = local_today()
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=(today - timedelta(days=7)).isoformat(),
            session_topic="Session one",
            state="present",
        ),
    )
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=(today - timedelta(days=3)).isoformat(),
            session_topic="Session two",
            state="absent",
        ),
    )
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="A1",
            title="First assignment",
            due_date=(today - timedelta(days=5)).isoformat(),
        ),
    )
    record_submission(
        ctx,
        AssignmentSubmission(student_id=student_id, assignment_code="A1", grade=80.0),
    )
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="A2",
            title="Second assignment",
            due_date=(today - timedelta(days=2)).isoformat(),
        ),
    )

    progress = student_progress(ctx, student_id)
    assert progress["attendance_total"] == 2
    assert progress["attendance_rate"] == 0.5
    assert progress["assignments_total"] == 2
    assert progress["assignments_submitted"] == 1
    assert progress["assignments_overdue"] == 1
    assert progress["average_grade"] == 80.0
    expected = round((0.45 * 0.5 + 0.35 * 0.5 + 0.20 * 0.8) * 100, 1)
    assert progress["progress_percent"] == expected


def test_deadline_reminder_is_sent_once_per_assignment(ctx) -> None:
    student_id = _student(ctx)
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="DUE-SOON",
            title="Due soon",
            due_date=(local_today() + timedelta(days=2)).isoformat(),
        ),
    )
    first = run_deadline_reminders(ctx)
    second = run_deadline_reminders(ctx)
    assert first["sent"] == 1
    assert second["sent"] == 0
    assert second["skipped"] == 1
    assert ctx.db.scalar(
        "SELECT COUNT(*) FROM emails WHERE template_key = 'assignment_reminder'"
    ) == 1


def test_overdue_notice_is_sent_for_a_missed_deadline(ctx) -> None:
    student_id = _student(ctx)
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="LATE",
            title="Missed deadline",
            due_date=(local_today() - timedelta(days=4)).isoformat(),
        ),
    )
    result = run_overdue_notices(ctx)
    assert result["sent"] == 1
    assert ctx.db.scalar(
        "SELECT COUNT(*) FROM emails WHERE template_key = 'assignment_overdue'"
    ) == 1


def test_submitted_assignment_is_not_chased(ctx) -> None:
    student_id = _student(ctx)
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="DONE",
            title="Finished work",
            due_date=(local_today() - timedelta(days=4)).isoformat(),
        ),
    )
    record_submission(
        ctx,
        AssignmentSubmission(student_id=student_id, assignment_code="DONE", grade=70.0),
    )
    assert run_overdue_notices(ctx)["candidates"] == 0


def test_inactivity_detection_flags_a_quiet_student(ctx) -> None:
    student_id = _student(ctx)
    quiet_stamp = iso(now_utc() - timedelta(days=14))
    ctx.db.execute(
        "UPDATE students SET enrolled_at = ?, last_activity_at = ? WHERE student_id = ?",
        (quiet_stamp, quiet_stamp, student_id),
    )
    flagged = inactive_students(ctx)
    assert [item["student_id"] for item in flagged] == [student_id]

    result = run_inactivity_detection(ctx)
    assert result["flagged"] == [student_id]
    assert result["sent"] == 1
    assert ctx.db.scalar(
        "SELECT COUNT(*) FROM emails WHERE template_key = 'inactivity_nudge'"
    ) == 1

    again = run_inactivity_detection(ctx)
    assert again["sent"] == 0
    assert again["skipped"] == 1


def test_active_student_is_not_flagged(ctx) -> None:
    student_id = _student(ctx)
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=local_today().isoformat(),
            session_topic="Today",
            state="present",
        ),
    )
    assert inactive_students(ctx) == []
