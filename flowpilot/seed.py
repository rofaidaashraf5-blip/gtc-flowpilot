"""Simulated data for the GTC programme.

Applicants come from ``data/sample_applicants.json``. Decisions, enrolments,
attendance and assignments are generated here so the dashboard, the monitoring
jobs and the weekly report all have something real to work with.

Every seeded record goes through the same services the API uses, so the sample
data exercises validation, duplicate protection, the analyzer, routing, the
human status rules and the email path.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from .config import REPO_ROOT
from .models import (
    ApplicationCreate,
    AssignmentCreate,
    AssignmentSubmission,
    AttendanceCreate,
    StatusChangeRequest,
)
from .services.analysis import analyse_application
from .services.applications import submit_application
from .services.context import ServiceContext
from .services.monitoring import (
    create_assignment,
    enrol_student,
    record_attendance,
    record_submission,
    run_deadline_reminders,
    run_inactivity_detection,
    run_overdue_notices,
)
from .services.routing import route_application
from .services.status import change_status
from .timeutil import iso, local_today, now_utc

SAMPLE_PATH = REPO_ROOT / "data" / "sample_applicants.json"

REVIEWER = "Layla Hassan"
COHORT = "GTC-2026-Cohort-2"

# Index into the sample file -> the human decision the reviewer recorded.
DECISIONS: dict[int, tuple[str, ...]] = {
    0: ("under_review", "shortlisted", "interview_scheduled", "accepted"),
    3: ("under_review", "shortlisted", "interview_scheduled", "accepted"),
    6: ("under_review", "shortlisted", "interview_scheduled", "accepted"),
    9: ("under_review", "shortlisted", "interview_scheduled", "accepted"),
    1: ("under_review", "shortlisted"),
    7: ("under_review", "shortlisted"),
    4: ("under_review",),
    10: ("under_review",),
    2: ("rejected",),
    8: ("rejected",),
}

NOTES = {
    "under_review": "Application read in full, moving to the review queue.",
    "shortlisted": "Strong written answers and a project we can discuss in interview.",
    "interview_scheduled": "Interview slot agreed with the candidate by email.",
    "accepted": "Interview done, offer sent after the panel agreed.",
    "rejected": "Track fit is not there yet, invited to apply next cycle.",
}

ENROLLED_INDICES = (0, 3, 6, 9)
INACTIVE_INDEX = 9


def load_applicants(path: Path | None = None) -> list[dict[str, Any]]:
    source = path or SAMPLE_PATH
    return json.loads(source.read_text(encoding="utf-8"))


def _apply_decision(ctx: ServiceContext, application_id: str, target: str) -> str:
    request = StatusChangeRequest(to_status=target, actor=REVIEWER, note=NOTES[target])
    result = change_status(ctx, application_id, request, actor_role="reviewer")
    return result["email_state"]


def _session_dates(offset_days: list[int]) -> list[str]:
    today = local_today()
    return [(today - timedelta(days=offset)).isoformat() for offset in offset_days]


def _seed_monitoring(ctx: ServiceContext, student_id: str, *, inactive: bool) -> None:
    """Attendance and assignments for one student, backdated to look like real history."""
    topics = [
        "Python and automation basics",
        "APIs and integration patterns",
        "Data quality and validation",
        "Review and feedback session",
    ]
    if inactive:
        dates = _session_dates([21, 18, 14, 12])
        states = ["present", "present", "absent", "absent"]
    else:
        dates = _session_dates([21, 14, 7, 2])
        states = ["present", "present", "absent", "present"]

    for session_date, state, topic in zip(dates, states, topics):
        record_attendance(
            ctx,
            AttendanceCreate(
                student_id=student_id,
                session_date=session_date,
                session_topic=topic,
                state=state,
            ),
        )

    today = local_today()
    if inactive:
        plan = [
            ("W1-REPORT", "Weekly operations report", -16, -15, 78.0),
            ("W2-PIPELINE", "Application pipeline exercise", -9, None, None),
        ]
    else:
        plan = [
            ("W1-REPORT", "Weekly operations report", -12, -11, 88.0),
            ("W2-PIPELINE", "Application pipeline exercise", -5, -4, 76.0),
            ("W3-DASHBOARD", "Dashboard review", 2, None, None),
            ("W4-REVIEW", "Peer review write-up", -3, None, None),
        ]
    for code, title, due_offset, submitted_offset, grade in plan:
        create_assignment(
            ctx,
            AssignmentCreate(
                student_id=student_id,
                assignment_code=code,
                title=title,
                due_date=(today + timedelta(days=due_offset)).isoformat(),
            ),
        )
        if submitted_offset is not None:
            record_submission(
                ctx,
                AssignmentSubmission(
                    student_id=student_id,
                    assignment_code=code,
                    submitted_at=(today + timedelta(days=submitted_offset)).isoformat(),
                    grade=grade,
                ),
            )

    # Simulated history: the cohort enrolled weeks ago, and the inactive
    # student has not been seen for twelve days.
    enrolled_offset = 30 if inactive else 22
    ctx.db.execute(
        "UPDATE students SET enrolled_at = ? WHERE student_id = ?",
        (iso(now_utc() - timedelta(days=enrolled_offset)), student_id),
    )
    if inactive:
        ctx.db.execute(
            "UPDATE students SET last_activity_at = ? WHERE student_id = ?",
            (iso(now_utc() - timedelta(days=12)), student_id),
        )


def seed(ctx: ServiceContext, *, reset: bool = False, verbose: bool = False) -> dict[str, Any]:
    """Create the sample dataset. Returns a summary of what was created."""
    if reset:
        ctx.db.reset()

    existing = int(ctx.db.scalar("SELECT COUNT(*) FROM applications") or 0)
    if existing and not reset:
        return {
            "skipped": True,
            "reason": "applications already exist; pass --reset to rebuild the dataset",
            "applications": existing,
        }

    applicants = load_applicants()
    created: list[str] = []
    for item in applicants:
        payload = ApplicationCreate(**item)
        submission = submit_application(ctx, payload)
        application_id = submission["application_id"]
        analyse_application(ctx, application_id)
        route_application(ctx, application_id)
        created.append(application_id)
        if verbose:
            print(f"  seeded {application_id} {payload.full_name} ({payload.track})")

    decisions_applied: dict[str, int] = {}
    for index, steps in DECISIONS.items():
        application_id = created[index]
        for target in steps:
            _apply_decision(ctx, application_id, target)
            decisions_applied[target] = decisions_applied.get(target, 0) + 1

    students: list[str] = []
    for index in ENROLLED_INDICES:
        enrolment = enrol_student(ctx, created[index], COHORT)
        student_id = enrolment["student_id"]
        students.append(student_id)
        _seed_monitoring(ctx, student_id, inactive=index == INACTIVE_INDEX)

    jobs = {
        "deadline_reminders": run_deadline_reminders(ctx),
        "overdue_notices": run_overdue_notices(ctx),
        "inactivity_detection": run_inactivity_detection(ctx),
    }

    return {
        "skipped": False,
        "applications": len(created),
        "application_ids": created,
        "decisions": decisions_applied,
        "students": students,
        "jobs": jobs,
        "cohort": COHORT,
    }
