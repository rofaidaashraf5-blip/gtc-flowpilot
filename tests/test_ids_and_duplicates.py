"""Identifier generation and duplicate protection."""

from __future__ import annotations

import re

import pytest

from flowpilot.ids import next_application_id, next_student_id
from flowpilot.services.applications import submit_application
from flowpilot.services.errors import DuplicateApplication
from tests.conftest import application_payload

ID_PATTERN = re.compile(r"^GTC-\d{4}-(AIA|DAT|WEB)-\d{4}$")


def test_application_id_format(database) -> None:
    application_id = next_application_id(database, "ai_automation", 2026)
    assert ID_PATTERN.match(application_id)
    assert application_id == "GTC-2026-AIA-0001"


def test_sequence_is_per_track_and_year(database) -> None:
    first = next_application_id(database, "ai_automation", 2026)
    second = next_application_id(database, "ai_automation", 2026)
    other_track = next_application_id(database, "data_analytics", 2026)
    next_year = next_application_id(database, "ai_automation", 2027)
    assert (first, second) == ("GTC-2026-AIA-0001", "GTC-2026-AIA-0002")
    assert other_track == "GTC-2026-DAT-0001"
    assert next_year == "GTC-2027-AIA-0001"


def test_student_id_format(database) -> None:
    assert next_student_id(database) == "GTC-STU-0001"
    assert next_student_id(database) == "GTC-STU-0002"


def test_unknown_track_has_no_identifier(database) -> None:
    with pytest.raises(KeyError):
        next_application_id(database, "marketing", 2026)


def test_submission_stores_and_returns_id(ctx) -> None:
    result = submit_application(ctx, application_payload())
    assert ID_PATTERN.match(result["application_id"])
    assert result["status"] == "submitted"
    assert result["confirmation_email"] == "sent"
    stored = ctx.db.query_one(
        "SELECT application_id, status FROM applications WHERE application_id = ?",
        (result["application_id"],),
    )
    assert stored is not None
    assert stored["status"] == "submitted"


def test_duplicate_submission_is_rejected_with_existing_id(ctx) -> None:
    first = submit_application(ctx, application_payload())
    with pytest.raises(DuplicateApplication) as excinfo:
        submit_application(ctx, application_payload())
    assert excinfo.value.existing_application_id == first["application_id"]
    total = ctx.db.scalar("SELECT COUNT(*) FROM applications")
    assert total == 1


def test_duplicate_check_ignores_email_case(ctx) -> None:
    first = submit_application(ctx, application_payload())
    with pytest.raises(DuplicateApplication) as excinfo:
        submit_application(ctx, application_payload(email="TEST.Applicant@Example.com"))
    assert excinfo.value.existing_application_id == first["application_id"]


def test_same_email_on_another_track_is_allowed(ctx) -> None:
    submit_application(ctx, application_payload())
    second = submit_application(ctx, application_payload(track="data_analytics"))
    assert second["track"] == "data_analytics"
    assert ctx.db.scalar("SELECT COUNT(*) FROM applications") == 2


def test_confirmation_email_is_logged(ctx, submitted) -> None:
    row = ctx.db.query_one(
        "SELECT template_key, state, recipient FROM emails WHERE application_id = ?",
        (submitted["application_id"],),
    )
    assert row is not None
    assert row["template_key"] == "application_received"
    assert row["state"] == "sent"
    assert row["recipient"] == "test.applicant@example.com"
