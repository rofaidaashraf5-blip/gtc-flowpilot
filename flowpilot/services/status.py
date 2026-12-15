"""Human status decisions.

This module is the only place an application status changes. The role check and
the transition table together mean that no automated step, and no AI
recommendation, can move an application to ``accepted`` or ``rejected``.
"""

from __future__ import annotations

from typing import Any

from ..domain import (
    ALLOWED_TRANSITIONS,
    HUMAN_ROLES,
    STATUS_TEMPLATE_KEYS,
    STATUSES,
    track_label,
)
from ..logging_setup import get_logger
from ..models import StatusChangeRequest
from ..timeutil import now_iso
from .applications import get_application
from .audit import workflow_run
from .communication import send_status_email
from .context import ServiceContext
from .errors import InvalidTransition, NotAuthorised

LOGGER = get_logger("status")


def change_status(
    ctx: ServiceContext,
    application_id: str,
    request: StatusChangeRequest,
    *,
    actor_role: str,
) -> dict[str, Any]:
    """Apply a human status change, mirror it to the sheet and send the status email."""
    if actor_role not in HUMAN_ROLES:
        raise NotAuthorised(
            f"role {actor_role!r} cannot change an application status; "
            f"allowed roles: {', '.join(sorted(HUMAN_ROLES))}"
        )
    record = get_application(ctx, application_id)
    current = record["status"]
    requested = request.to_status
    if requested not in STATUSES:
        raise InvalidTransition(current, requested)
    if requested not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(current, requested)

    with workflow_run(ctx, "status_communication") as run:
        with ctx.db.transaction() as tx:
            cursor = tx.execute(
                "INSERT INTO status_changes (application_id, from_status, to_status, actor, "
                "actor_role, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    application_id,
                    current,
                    requested,
                    request.actor,
                    actor_role,
                    request.note,
                    now_iso(),
                ),
            )
            status_change_id = int(cursor.lastrowid)
            tx.execute(
                "UPDATE applications SET status = ?, updated_at = ? WHERE application_id = ?",
                (requested, now_iso(), application_id),
            )
            tx.execute(
                "UPDATE review_assignments SET state = 'reviewed', reviewer = ? "
                "WHERE application_id = ? AND state = 'pending'",
                (request.actor, application_id),
            )
        run.add_items()
        run.detail(
            application_id=application_id,
            from_status=current,
            to_status=requested,
            actor_role=actor_role,
        )

        ctx.sheets.update_application_status(application_id, requested)

        email_state = "not_required"
        template_key = STATUS_TEMPLATE_KEYS.get(requested)
        if template_key:
            outcome = send_status_email(
                ctx,
                application={**record, "status": requested},
                template_key=template_key,
                status_change_id=status_change_id,
            )
            email_state = outcome.state
            run.detail(email_template=template_key, email_state=email_state)

    LOGGER.info(
        "status changed application_id=%s from=%s to=%s role=%s",
        application_id,
        current,
        requested,
        actor_role,
    )
    return {
        "application_id": application_id,
        "previous_status": current,
        "status": requested,
        "track_label": track_label(record["track"]),
        "actor": request.actor,
        "actor_role": actor_role,
        "status_change_id": status_change_id,
        "email_template": template_key,
        "email_state": email_state,
    }


def status_history(ctx: ServiceContext, application_id: str) -> list[dict[str, Any]]:
    rows = ctx.db.query(
        "SELECT from_status, to_status, actor, actor_role, note, created_at FROM status_changes "
        "WHERE application_id = ? ORDER BY id",
        (application_id,),
    )
    return [dict(row) for row in rows]
