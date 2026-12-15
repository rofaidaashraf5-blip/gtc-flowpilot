"""Input validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from flowpilot.models import ApplicationCreate
from flowpilot.validation import ValidationFailure, dedupe_hash, normalise_email, normalise_phone
from tests.conftest import application_payload


def test_valid_application_is_accepted() -> None:
    payload = application_payload()
    assert payload.email == "test.applicant@example.com"
    assert payload.track == "ai_automation"


@pytest.mark.parametrize(
    "field,value",
    [
        ("email", "not-an-email"),
        ("email", "missing@domain"),
        ("phone", "abc"),
        ("phone", "123"),
        ("track", "marketing"),
        ("graduation_year", 2015),
        ("graduation_year", 2040),
        ("weekly_hours", 0),
        ("weekly_hours", 60),
        ("full_name", "A"),
        ("linkedin_url", "not a url"),
        ("portfolio_url", "ftp://example.com/cv"),
    ],
)
def test_invalid_values_are_rejected(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        application_payload(**{field: value})


def test_short_free_text_is_rejected() -> None:
    with pytest.raises(ValidationError):
        application_payload(motivation="too short")


def test_consent_is_required() -> None:
    with pytest.raises(ValidationError):
        application_payload(consent=False)


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ApplicationCreate(**{**application_payload().model_dump(), "salary_expectation": "high"})


def test_email_is_lowercased_and_phone_keeps_digits() -> None:
    payload = application_payload(email="Mixed.Case@Example.COM", phone="+20 100 000 0000")
    assert payload.email == "mixed.case@example.com"
    assert normalise_phone(payload.phone) == "+20 100 000 0000"


def test_normalise_helpers_raise_validation_failure() -> None:
    with pytest.raises(ValidationFailure):
        normalise_email("bad")
    with pytest.raises(ValidationFailure):
        normalise_phone("++")


def test_dedupe_hash_is_stable_and_email_case_insensitive() -> None:
    first = dedupe_hash("Person@Example.com", "ai_automation")
    second = dedupe_hash("person@example.com", "AI_Automation")
    assert first == second
    assert first != dedupe_hash("person@example.com", "data_analytics")
