"""Email templates and the single send path.

The guard in :func:`send_email` is the code-level enforcement of the rule that
an acceptance or rejection email can only follow a human status change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..adapters.base import AdapterError, EmailMessage, SendResult
from ..domain import HUMAN_ROLES, OFFER_TEMPLATES, STATUS_TEMPLATE_KEYS, track_label
from ..logging_setup import get_logger, mask_email
from ..timeutil import now_iso
from .audit import record_failure
from .context import ServiceContext
from .errors import NotAuthorised

LOGGER = get_logger("communication")

TEMPLATES: dict[str, dict[str, str]] = {
    "application_received": {
        "subject": "GTC internship application received ({application_id})",
        "body": (
            "Hello {first_name},\n\n"
            "We received your application for the {track_label} internship at GTC. "
            "Your application ID is {application_id}.\n\n"
            "A reviewer will read your answers and the analysis of your application. "
            "You will hear from us by email as soon as your status changes. You can reply "
            "to this message if anything in your application needs correcting.\n\n"
            "Thank you for applying.\n"
            "GTC Internship Team"
        ),
    },
    "status_under_review": {
        "subject": "Your GTC application {application_id} is under review",
        "body": (
            "Hello {first_name},\n\n"
            "Your application {application_id} for the {track_label} internship is now with "
            "a reviewer. We look at your written answers, your projects and how they fit the "
            "track you chose.\n\n"
            "We will write again when the review is complete.\n"
            "GTC Internship Team"
        ),
    },
    "status_shortlisted": {
        "subject": "You are shortlisted for the GTC {track_label} internship",
        "body": (
            "Hello {first_name},\n\n"
            "Good news: your application {application_id} has been shortlisted for the "
            "{track_label} internship. A reviewer has read your application and wants to take "
            "it further.\n\n"
            "The next step is a short technical conversation. We will send the date and time "
            "by email shortly.\n"
            "GTC Internship Team"
        ),
    },
    "status_interview_scheduled": {
        "subject": "Interview scheduled for your GTC application {application_id}",
        "body": (
            "Hello {first_name},\n\n"
            "Your interview for the {track_label} internship has been scheduled. "
            "The reviewer will confirm the exact time and the meeting link in a separate "
            "message.\n\n"
            "Before the interview, be ready to walk through one project end to end: what you "
            "built, what you owned and what you would change.\n"
            "GTC Internship Team"
        ),
    },
    "status_accepted": {
        "subject": "Welcome to the GTC {track_label} internship",
        "body": (
            "Hello {first_name},\n\n"
            "We are pleased to offer you a place in the {track_label} internship at GTC. "
            "Your application ID is {application_id}.\n\n"
            "Your onboarding email with the cohort start date, the weekly schedule and the "
            "first assignment will follow from the programme team.\n\n"
            "We are glad you applied.\n"
            "GTC Internship Team"
        ),
    },
    "status_rejected": {
        "subject": "Your GTC application {application_id}",
        "body": (
            "Hello {first_name},\n\n"
            "Thank you for applying to the {track_label} internship at GTC. After review we "
            "are not moving your application {application_id} forward this cycle.\n\n"
            "The reviewer noted the gaps in your application, and closing them would make a "
            "stronger application next cycle. You are welcome to apply again.\n\n"
            "Thank you for the time you put into the application.\n"
            "GTC Internship Team"
        ),
    },
    "assignment_reminder": {
        "subject": "Reminder: {assignment_title} is due {due_date}",
        "body": (
            "Hello {first_name},\n\n"
            "This is a reminder that {assignment_title} ({assignment_code}) is due on "
            "{due_date}. You have {days_left} day(s) left.\n\n"
            "If something is blocking you, reply to this message and the programme team will "
            "help.\n"
            "GTC Programme Team"
        ),
    },
    "assignment_overdue": {
        "subject": "Overdue: {assignment_title} ({assignment_code})",
        "body": (
            "Hello {first_name},\n\n"
            "{assignment_title} ({assignment_code}) was due on {due_date} and has not been "
            "submitted yet.\n\n"
            "Please submit it as soon as you can, or reply to tell the programme team what is "
            "blocking you so we can adjust the plan.\n"
            "GTC Programme Team"
        ),
    },
    "inactivity_nudge": {
        "subject": "We have not seen you in the {track_label} programme",
        "body": (
            "Hello {first_name},\n\n"
            "There has been no activity on your account for {inactive_days} days. The last "
            "activity we recorded was on {last_activity}.\n\n"
            "If something is making it hard to keep up, reply to this message. A short catch-up "
            "call usually gets things moving again.\n"
            "GTC Programme Team"
        ),
    },
    "weekly_report": {
        "subject": "GTC operations report for the week of {week_start}",
        "body": (
            "Hello,\n\n"
            "The weekly operations report for {week_start} to {week_end} is below.\n\n"
            "{summary}\n\n"
            "Key figures:\n"
            "- Applications on record: {applications_total} ({applications_new_this_week} new this week)\n"
            "- Shortlist rate: {shortlist_rate}\n"
            "- Acceptance rate: {acceptance_rate}\n"
            "- Attendance rate: {attendance_rate}\n"
            "- Assignment submission rate: {assignment_submission_rate}\n"
            "- Students inactive for more than seven days: {students_inactive}\n\n"
            "The full report is stored with the operations dashboard.\n"
            "GTC Operations"
        ),
    },
}


@dataclass(frozen=True)
class EmailOutcome:
    template_key: str
    state: str
    reference: str | None
    attempts: int
    error: str | None = None


def render(template_key: str, values: dict[str, Any]) -> tuple[str, str]:
    template = TEMPLATES.get(template_key)
    if template is None:
        raise KeyError(f"unknown email template: {template_key}")
    subject = template["subject"].format(**values)
    body = template["body"].format(**values)
    return subject, body


def _assert_offer_authorised(ctx: ServiceContext, message: EmailMessage) -> None:
    """Acceptance and rejection emails require a human-authored status change."""
    if message.template_key not in OFFER_TEMPLATES:
        return
    if message.status_change_id is None:
        raise NotAuthorised(
            f"{message.template_key} requires a human status change; none was supplied"
        )
    row = ctx.db.query_one(
        "SELECT application_id, to_status, actor_role FROM status_changes WHERE id = ?",
        (message.status_change_id,),
    )
    if row is None:
        raise NotAuthorised(f"status change {message.status_change_id} does not exist")
    if row["actor_role"] not in HUMAN_ROLES:
        raise NotAuthorised(
            f"status change {message.status_change_id} was made by role {row['actor_role']}, "
            "which is not a human reviewer role"
        )
    if row["application_id"] != message.application_id:
        raise NotAuthorised("status change does not belong to this application")
    expected = STATUS_TEMPLATE_KEYS.get(row["to_status"])
    if expected != message.template_key:
        raise NotAuthorised(
            f"template {message.template_key} does not match status {row['to_status']}"
        )


def send_email(ctx: ServiceContext, message: EmailMessage) -> EmailOutcome:
    """Send one email through the adapter and record the outcome in the email log."""
    _assert_offer_authorised(ctx, message)
    attempts = 0
    error: str | None = None
    reference: str | None = None
    try:
        result: SendResult = ctx.email.send(message)
        attempts = result.attempts
        state = result.state
        reference = result.reference
    except AdapterError as exc:
        attempts = exc.attempts
        state = "failed"
        error = str(exc)[:300]
        record_failure(
            ctx,
            "email_delivery",
            error,
            template_key=message.template_key,
            application_id=message.application_id,
            student_id=message.student_id,
        )
    except Exception as exc:  # noqa: BLE001 - adapter boundary
        attempts = 1
        state = "failed"
        error = f"{type(exc).__name__}: {exc}"[:300]
        record_failure(
            ctx,
            "email_delivery",
            error,
            template_key=message.template_key,
            application_id=message.application_id,
            student_id=message.student_id,
        )

    ctx.db.execute(
        "INSERT INTO emails (application_id, student_id, template_key, recipient, subject, body, "
        "provider, state, attempts, error, status_change_id, dedupe_key, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            message.application_id,
            message.student_id,
            message.template_key,
            message.to,
            message.subject,
            message.body,
            ctx.email.provider_name,
            state,
            attempts,
            error,
            message.status_change_id,
            message.dedupe_key,
            now_iso(),
        ),
    )
    LOGGER.info(
        "email template=%s state=%s recipient=%s attempts=%s",
        message.template_key,
        state,
        mask_email(message.to),
        attempts,
    )
    return EmailOutcome(
        template_key=message.template_key,
        state=state,
        reference=reference,
        attempts=attempts,
        error=error,
    )


def send_status_email(
    ctx: ServiceContext,
    *,
    application: dict[str, Any],
    template_key: str,
    status_change_id: int,
) -> EmailOutcome:
    values = {
        "first_name": str(application["full_name"]).split()[0],
        "application_id": application["application_id"],
        "track_label": track_label(application["track"]),
    }
    subject, body = render(template_key, values)
    message = EmailMessage(
        to=application["email"],
        subject=subject,
        body=body,
        template_key=template_key,
        application_id=application["application_id"],
        status_change_id=status_change_id,
        meta={"track": application["track"]},
    )
    return send_email(ctx, message)
