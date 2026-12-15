"""Student monitoring: enrolment, attendance, assignments, deadlines and inactivity.

The scheduled jobs are ordinary functions so the scheduler, the API and the demo
all call the same code.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from ..adapters.base import EmailMessage
from ..domain import track_label
from ..ids import next_student_id
from ..logging_setup import get_logger
from ..models import AssignmentCreate, AssignmentSubmission, AttendanceCreate
from ..timeutil import local_today, now_iso, parse_iso
from .applications import get_application
from .audit import workflow_run
from .communication import render, send_email
from .context import ServiceContext
from .errors import NotFound, RuleViolation

LOGGER = get_logger("monitoring")

INACTIVE_DAYS = 7
DEADLINE_WINDOW_DAYS = 3
REMINDER_COOLDOWN_DAYS = 3
OVERDUE_COOLDOWN_DAYS = 7
INACTIVITY_COOLDOWN_DAYS = 7


def _student(ctx: ServiceContext, student_id: str) -> dict[str, Any]:
    row = ctx.db.query_one("SELECT * FROM students WHERE student_id = ?", (student_id,))
    if row is None:
        raise NotFound("student", student_id)
    return dict(row)


def enrol_student(ctx: ServiceContext, application_id: str, cohort: str) -> dict[str, Any]:
    """Create the student record for an accepted applicant."""
    application = get_application(ctx, application_id)
    if application["status"] != "accepted":
        raise RuleViolation(
            "only an accepted application can be enrolled; "
            f"{application_id} is {application['status']}"
        )
    existing = ctx.db.query_one(
        "SELECT student_id FROM students WHERE application_id = ?", (application_id,)
    )
    if existing is not None:
        raise RuleViolation(f"{application_id} is already enrolled as {existing['student_id']}")

    with workflow_run(ctx, "student_enrolment") as run:
        with ctx.db.transaction() as tx:
            student_id = next_student_id(ctx.db, connection=tx)
            tx.execute(
                "INSERT INTO students (student_id, application_id, full_name, email, track, cohort, "
                "enrolled_at, status, last_activity_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)",
                (
                    student_id,
                    application_id,
                    application["full_name"],
                    application["email"],
                    application["track"],
                    cohort,
                    now_iso(),
                    now_iso(),
                ),
            )
        record = _student(ctx, student_id)
        run.add_items()
        run.detail(student_id=student_id, application_id=application_id, cohort=cohort)

    ctx.sheets.mirror_student(record)
    LOGGER.info("student enrolled student_id=%s application_id=%s", student_id, application_id)
    return {
        "student_id": student_id,
        "application_id": application_id,
        "track": record["track"],
        "cohort": cohort,
        "status": "active",
    }


def record_attendance(ctx: ServiceContext, payload: AttendanceCreate) -> dict[str, Any]:
    student = _student(ctx, payload.student_id)
    ctx.db.execute(
        "INSERT INTO attendance (student_id, session_date, session_topic, state) "
        "VALUES (?, ?, ?, ?) ON CONFLICT(student_id, session_date) DO UPDATE SET "
        "session_topic = excluded.session_topic, state = excluded.state",
        (
            student["student_id"],
            payload.session_date.isoformat(),
            payload.session_topic,
            payload.state,
        ),
    )
    ctx.db.execute(
        "UPDATE students SET last_activity_at = ? WHERE student_id = ?",
        (now_iso(), student["student_id"]),
    )
    return {
        "student_id": student["student_id"],
        "session_date": payload.session_date.isoformat(),
        "state": payload.state,
    }


def create_assignment(ctx: ServiceContext, payload: AssignmentCreate) -> dict[str, Any]:
    student = _student(ctx, payload.student_id)
    ctx.db.execute(
        "INSERT INTO assignments (student_id, assignment_code, title, due_date) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(student_id, assignment_code) DO UPDATE SET title = excluded.title, "
        "due_date = excluded.due_date",
        (
            student["student_id"],
            payload.assignment_code,
            payload.title,
            payload.due_date.isoformat(),
        ),
    )
    return {
        "student_id": student["student_id"],
        "assignment_code": payload.assignment_code,
        "title": payload.title,
        "due_date": payload.due_date.isoformat(),
        "state": "pending",
    }


def record_submission(ctx: ServiceContext, payload: AssignmentSubmission) -> dict[str, Any]:
    student = _student(ctx, payload.student_id)
    row = ctx.db.query_one(
        "SELECT assignment_code, due_date FROM assignments WHERE student_id = ? "
        "AND assignment_code = ?",
        (student["student_id"], payload.assignment_code),
    )
    if row is None:
        raise NotFound("assignment", f"{student['student_id']}/{payload.assignment_code}")
    submitted = (payload.submitted_at or local_today()).isoformat()
    ctx.db.execute(
        "UPDATE assignments SET submitted_at = ?, grade = ? WHERE student_id = ? "
        "AND assignment_code = ?",
        (submitted, payload.grade, student["student_id"], payload.assignment_code),
    )
    ctx.db.execute(
        "UPDATE students SET last_activity_at = ? WHERE student_id = ?",
        (now_iso(), student["student_id"]),
    )
    return {
        "student_id": student["student_id"],
        "assignment_code": payload.assignment_code,
        "submitted_at": submitted,
        "grade": payload.grade,
        "late": submitted > row["due_date"],
    }


def list_students(ctx: ServiceContext) -> list[dict[str, Any]]:
    rows = ctx.db.query("SELECT * FROM students ORDER BY student_id")
    return [dict(row) for row in rows]


def _last_activity(student: dict[str, Any], ctx: ServiceContext) -> date:
    candidates: list[date] = [parse_iso(student["enrolled_at"]).date()]
    if student["last_activity_at"]:
        candidates.append(parse_iso(student["last_activity_at"]).date())
    attendance = ctx.db.query_one(
        "SELECT MAX(session_date) AS latest FROM attendance WHERE student_id = ?",
        (student["student_id"],),
    )
    if attendance and attendance["latest"]:
        candidates.append(date.fromisoformat(attendance["latest"]))
    submission = ctx.db.query_one(
        "SELECT MAX(submitted_at) AS latest FROM assignments WHERE student_id = ?",
        (student["student_id"],),
    )
    if submission and submission["latest"]:
        candidates.append(date.fromisoformat(submission["latest"]))
    activity = ctx.db.query_one(
        "SELECT MAX(activity_date) AS latest FROM student_activity WHERE student_id = ?",
        (student["student_id"],),
    )
    if activity and activity["latest"]:
        candidates.append(date.fromisoformat(activity["latest"]))
    return max(candidates)


def student_progress(ctx: ServiceContext, student_id: str) -> dict[str, Any]:
    student = _student(ctx, student_id)
    today = local_today()
    attendance = ctx.db.query(
        "SELECT state FROM attendance WHERE student_id = ?", (student["student_id"],)
    )
    attendance_total = len(attendance)
    attendance_present = sum(1 for row in attendance if row["state"] == "present")
    attendance_rate = attendance_present / attendance_total if attendance_total else 0.0

    assignments = ctx.db.query(
        "SELECT assignment_code, title, due_date, submitted_at, grade FROM assignments "
        "WHERE student_id = ? ORDER BY due_date",
        (student["student_id"],),
    )
    assignments_total = len(assignments)
    submitted = sum(1 for row in assignments if row["submitted_at"])
    overdue = sum(
        1 for row in assignments if not row["submitted_at"] and row["due_date"] < today.isoformat()
    )
    grades = [row["grade"] for row in assignments if row["grade"] is not None]
    average_grade = sum(grades) / len(grades) if grades else None
    submission_rate = submitted / assignments_total if assignments_total else 0.0

    if grades:
        grade_ratio = min(1.0, (average_grade or 0.0) / 100.0)
        progress = 0.45 * submission_rate + 0.35 * attendance_rate + 0.20 * grade_ratio
    else:
        progress = 0.55 * submission_rate + 0.45 * attendance_rate

    last_activity = _last_activity(student, ctx)
    days_since_activity = (today - last_activity).days
    return {
        "student_id": student["student_id"],
        "full_name": student["full_name"],
        "track": student["track"],
        "track_label": track_label(student["track"]),
        "cohort": student["cohort"],
        "status": student["status"],
        "attendance_total": attendance_total,
        "attendance_present": attendance_present,
        "attendance_rate": round(attendance_rate, 3),
        "assignments_total": assignments_total,
        "assignments_submitted": submitted,
        "assignments_overdue": overdue,
        "submission_rate": round(submission_rate, 3),
        "average_grade": None if average_grade is None else round(average_grade, 1),
        "progress_percent": round(progress * 100, 1),
        "last_activity": last_activity.isoformat(),
        "days_since_activity": days_since_activity,
        "inactive": days_since_activity > INACTIVE_DAYS,
        "assignments": [
            {
                "assignment_code": row["assignment_code"],
                "title": row["title"],
                "due_date": row["due_date"],
                "submitted_at": row["submitted_at"],
                "grade": row["grade"],
                "state": (
                    "submitted"
                    if row["submitted_at"]
                    else ("overdue" if row["due_date"] < today.isoformat() else "pending")
                ),
            }
            for row in assignments
        ],
    }


def student_overview(ctx: ServiceContext) -> list[dict[str, Any]]:
    return [student_progress(ctx, student["student_id"]) for student in list_students(ctx)]


def inactive_students(
    ctx: ServiceContext, inactive_days: int = INACTIVE_DAYS
) -> list[dict[str, Any]]:
    return [
        progress
        for progress in student_overview(ctx)
        if progress["status"] == "active" and progress["days_since_activity"] > inactive_days
    ]


def _recent_email(ctx: ServiceContext, dedupe_key: str, cooldown_days: int) -> bool:
    row = ctx.db.query_one(
        "SELECT created_at FROM emails WHERE dedupe_key = ? AND state = 'sent' "
        "ORDER BY id DESC LIMIT 1",
        (dedupe_key,),
    )
    if row is None:
        return False
    sent_at = parse_iso(row["created_at"]).date()
    return (local_today() - sent_at).days < cooldown_days


def _student_email(
    ctx: ServiceContext,
    student: dict[str, Any],
    *,
    template_key: str,
    values: dict[str, Any],
    dedupe_key: str,
) -> str:
    subject, body = render(
        template_key,
        {
            "first_name": str(student["full_name"]).split()[0],
            "track_label": track_label(student["track"]),
            **values,
        },
    )
    outcome = send_email(
        ctx,
        EmailMessage(
            to=student["email"],
            subject=subject,
            body=body,
            template_key=template_key,
            student_id=student["student_id"],
            dedupe_key=dedupe_key,
            meta={"track": student["track"]},
        ),
    )
    return outcome.state


def run_deadline_reminders(
    ctx: ServiceContext, within_days: int = DEADLINE_WINDOW_DAYS
) -> dict[str, Any]:
    """Email students whose pending assignment falls due inside the window."""
    today = local_today()
    horizon = today + timedelta(days=within_days)
    rows = ctx.db.query(
        "SELECT a.student_id, a.assignment_code, a.title, a.due_date, s.full_name, s.email, s.track "
        "FROM assignments a JOIN students s ON s.student_id = a.student_id "
        "WHERE a.submitted_at IS NULL AND a.due_date >= ? AND a.due_date <= ? "
        "ORDER BY a.due_date",
        (today.isoformat(), horizon.isoformat()),
    )
    sent = 0
    skipped = 0
    with workflow_run(ctx, "assignment_reminders") as run:
        for row in rows:
            dedupe_key = f"deadline:{row['student_id']}:{row['assignment_code']}:{row['due_date']}"
            if _recent_email(ctx, dedupe_key, REMINDER_COOLDOWN_DAYS):
                skipped += 1
                continue
            days_left = (date.fromisoformat(row["due_date"]) - today).days
            state = _student_email(
                ctx,
                row,
                template_key="assignment_reminder",
                values={
                    "assignment_title": row["title"],
                    "assignment_code": row["assignment_code"],
                    "due_date": row["due_date"],
                    "days_left": days_left,
                },
                dedupe_key=dedupe_key,
            )
            if state == "sent":
                sent += 1
            run.add_items()
        run.detail(sent=sent, skipped_recent=skipped, candidates=len(rows))
    return {"job": "assignment_reminders", "candidates": len(rows), "sent": sent, "skipped": skipped}


def run_overdue_notices(ctx: ServiceContext) -> dict[str, Any]:
    """Email students with an assignment past its due date and not submitted."""
    today = local_today()
    rows = ctx.db.query(
        "SELECT a.student_id, a.assignment_code, a.title, a.due_date, s.full_name, s.email, s.track "
        "FROM assignments a JOIN students s ON s.student_id = a.student_id "
        "WHERE a.submitted_at IS NULL AND a.due_date < ? ORDER BY a.due_date",
        (today.isoformat(),),
    )
    sent = 0
    skipped = 0
    with workflow_run(ctx, "overdue_notices") as run:
        for row in rows:
            dedupe_key = f"overdue:{row['student_id']}:{row['assignment_code']}:{row['due_date']}"
            if _recent_email(ctx, dedupe_key, OVERDUE_COOLDOWN_DAYS):
                skipped += 1
                continue
            state = _student_email(
                ctx,
                row,
                template_key="assignment_overdue",
                values={
                    "assignment_title": row["title"],
                    "assignment_code": row["assignment_code"],
                    "due_date": row["due_date"],
                },
                dedupe_key=dedupe_key,
            )
            if state == "sent":
                sent += 1
            run.add_items()
        run.detail(sent=sent, skipped_recent=skipped, candidates=len(rows))
    return {"job": "overdue_notices", "candidates": len(rows), "sent": sent, "skipped": skipped}


def run_inactivity_detection(
    ctx: ServiceContext, inactive_days: int = INACTIVE_DAYS
) -> dict[str, Any]:
    """Flag active students with no recorded activity for more than ``inactive_days``."""
    flagged = inactive_students(ctx, inactive_days)
    sent = 0
    skipped = 0
    with workflow_run(ctx, "inactivity_detection") as run:
        for progress in flagged:
            student = _student(ctx, progress["student_id"])
            dedupe_key = f"inactive:{student['student_id']}:{local_today().isoformat()}"
            if _recent_email(ctx, dedupe_key, INACTIVITY_COOLDOWN_DAYS):
                skipped += 1
                continue
            state = _student_email(
                ctx,
                student,
                template_key="inactivity_nudge",
                values={
                    "inactive_days": progress["days_since_activity"],
                    "last_activity": progress["last_activity"],
                },
                dedupe_key=dedupe_key,
            )
            if state == "sent":
                sent += 1
            run.add_items()
        run.detail(flagged=len(flagged), sent=sent, skipped_recent=skipped)
    return {
        "job": "inactivity_detection",
        "flagged": [progress["student_id"] for progress in flagged],
        "sent": sent,
        "skipped": skipped,
    }
