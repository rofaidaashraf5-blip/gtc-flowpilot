"""Routing and the human-only status rules."""

from __future__ import annotations

import pytest

from flowpilot.adapters.base import EmailMessage
from flowpilot.domain import OFFER_TEMPLATES, QUEUES, STATUSES
from flowpilot.models import StatusChangeRequest
from flowpilot.services.applications import submit_application
from flowpilot.services.communication import send_email
from flowpilot.services.errors import InvalidTransition, NotAuthorised
from flowpilot.services.routing import queue_summary, route_application
from flowpilot.services.status import change_status, status_history
from tests.conftest import application_payload


def test_each_track_routes_to_its_own_queue(ctx) -> None:
    expected = {
        "ai_automation": "review_queue_ai_automation",
        "data_analytics": "review_queue_data_analytics",
        "web_development": "review_queue_web_development",
    }
    for index, (track, queue) in enumerate(expected.items()):
        submission = submit_application(
            ctx, application_payload(track=track, email=f"applicant{index}@example.com")
        )
        routed = route_application(ctx, submission["application_id"])
        assert routed["review_queue"] == queue


def test_queue_summary_covers_three_queues_and_six_statuses(ctx, submitted) -> None:
    route_application(ctx, submitted["application_id"])
    summary = queue_summary(ctx)
    assert {item["queue"] for item in summary} == set(QUEUES)
    for item in summary:
        assert set(item["counts_by_status"]) == set(STATUSES)
    automation = next(item for item in summary if item["track"] == "ai_automation")
    assert automation["counts_by_status"]["submitted"] == 1
    assert automation["awaiting_review"] == 1


def test_status_change_records_history_and_sends_email(ctx, submitted) -> None:
    application_id = submitted["application_id"]
    result = change_status(
        ctx,
        application_id,
        StatusChangeRequest(
            to_status="under_review", actor="Layla Hassan", note="Read in full, moving to review."
        ),
        actor_role="reviewer",
    )
    assert result["status"] == "under_review"
    assert result["email_template"] == "status_under_review"
    assert result["email_state"] == "sent"
    history = status_history(ctx, application_id)
    assert history[-1]["actor_role"] == "reviewer"
    assert history[-1]["to_status"] == "under_review"


def test_non_human_role_cannot_change_status(ctx, submitted) -> None:
    with pytest.raises(NotAuthorised):
        change_status(
            ctx,
            submitted["application_id"],
            StatusChangeRequest(
                to_status="under_review", actor="worker", note="Automated review pass."
            ),
            actor_role="system",
        )
    status = ctx.db.scalar(
        "SELECT status FROM applications WHERE application_id = ?",
        (submitted["application_id"],),
    )
    assert status == "submitted"


def test_invalid_transition_is_refused(ctx, submitted) -> None:
    with pytest.raises(InvalidTransition):
        change_status(
            ctx,
            submitted["application_id"],
            StatusChangeRequest(to_status="accepted", actor="Layla Hassan", note="Skipped steps."),
            actor_role="reviewer",
        )


def test_acceptance_email_requires_a_human_status_change(ctx, submitted) -> None:
    application_id = submitted["application_id"]
    with pytest.raises(NotAuthorised):
        send_email(
            ctx,
            EmailMessage(
                to="test.applicant@example.com",
                subject="Welcome",
                body="An automated step tried to send an offer.",
                template_key="status_accepted",
                application_id=application_id,
            ),
        )
    assert ctx.db.scalar("SELECT COUNT(*) FROM emails WHERE template_key = 'status_accepted'") == 0


def test_acceptance_email_rejects_a_system_authored_status_change(ctx, submitted) -> None:
    application_id = submitted["application_id"]
    ctx.db.execute(
        "INSERT INTO status_changes (application_id, from_status, to_status, actor, actor_role, "
        "note, created_at) VALUES (?, 'interview_scheduled', 'accepted', 'worker', 'system', "
        "'automatic', '2026-01-01T00:00:00+00:00')",
        (application_id,),
    )
    status_change_id = int(
        ctx.db.scalar("SELECT MAX(id) FROM status_changes WHERE application_id = ?", (application_id,))
    )
    with pytest.raises(NotAuthorised):
        send_email(
            ctx,
            EmailMessage(
                to="test.applicant@example.com",
                subject="Welcome",
                body="Offer email",
                template_key="status_accepted",
                application_id=application_id,
                status_change_id=status_change_id,
            ),
        )


def test_offer_email_template_must_match_the_status_change(ctx, submitted) -> None:
    application_id = submitted["application_id"]
    result = change_status(
        ctx,
        application_id,
        StatusChangeRequest(to_status="rejected", actor="Layla Hassan", note="Track fit missing."),
        actor_role="reviewer",
    )
    assert result["email_template"] == "status_rejected"
    with pytest.raises(NotAuthorised):
        send_email(
            ctx,
            EmailMessage(
                to="test.applicant@example.com",
                subject="Welcome",
                body="Offer email",
                template_key="status_accepted",
                application_id=application_id,
                status_change_id=result["status_change_id"],
            ),
        )


def test_full_human_path_sends_each_status_email_once(ctx, submitted) -> None:
    application_id = submitted["application_id"]
    steps = ["under_review", "shortlisted", "interview_scheduled", "accepted"]
    for target in steps:
        change_status(
            ctx,
            application_id,
            StatusChangeRequest(to_status=target, actor="Layla Hassan", note=f"Human step: {target}"),
            actor_role="reviewer",
        )
    templates = [
        row["template_key"]
        for row in ctx.db.query(
            "SELECT template_key FROM emails WHERE application_id = ? ORDER BY id",
            (application_id,),
        )
    ]
    assert templates == [
        "application_received",
        "status_under_review",
        "status_shortlisted",
        "status_interview_scheduled",
        "status_accepted",
    ]
    assert OFFER_TEMPLATES == {"status_accepted", "status_rejected"}
