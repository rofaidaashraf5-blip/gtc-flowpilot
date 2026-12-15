"""Shared pytest fixtures.

Every test runs against a temporary SQLite database, the mock email adapter and
a temporary outbox, so nothing touches the demo data or the network.
"""

from __future__ import annotations

from typing import Any

import pytest

from flowpilot.adapters.email_mock import MockEmailSender
from flowpilot.adapters.sheets_mock import MockSheetsStore
from flowpilot.config import get_settings, reset_settings_cache
from flowpilot.db import Database
from flowpilot.models import ApplicationCreate
from flowpilot.services.context import ServiceContext, build_context

BASE_APPLICATION: dict[str, Any] = {
    "full_name": "Test Applicant",
    "email": "test.applicant@example.com",
    "phone": "+20 100 000 0000",
    "track": "ai_automation",
    "university": "Test University",
    "major": "Computer Science",
    "graduation_year": 2027,
    "city": "Cairo",
    "linkedin_url": None,
    "portfolio_url": "https://github.com/test-applicant",
    "technical_background": (
        "I use Python every day and I have built REST API integrations with n8n "
        "workflows for two years. I write SQL against PostgreSQL and use pandas."
    ),
    "project_experience": (
        "I built an automation that reads Google Forms responses and writes them to "
        "Google Sheets through the Sheets API. It saved 5 hours of manual work weekly."
    ),
    "motivation": (
        "I want to automate the repetitive operations work in education companies and "
        "use LLMs to summarise applications for reviewers."
    ),
    "weekly_hours": 15,
    "heard_about": "Tests",
}


def application_payload(**overrides: Any) -> ApplicationCreate:
    data = {**BASE_APPLICATION, **overrides}
    return ApplicationCreate(**data)


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOWPILOT_DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("FLOWPILOT_OUTBOX_DIR", str(tmp_path / "outbox"))
    monkeypatch.setenv("FLOWPILOT_LOG_LEVEL", "ERROR")
    monkeypatch.setenv("FLOWPILOT_RETRY_BASE_DELAY_SECONDS", "0")
    monkeypatch.setenv("FLOWPILOT_EMAIL_PROVIDER", "mock")
    monkeypatch.setenv("FLOWPILOT_AI_PROVIDER", "offline")
    monkeypatch.setenv("FLOWPILOT_SHEETS_PROVIDER", "mock")
    reset_settings_cache()
    resolved = get_settings(refresh=True)
    yield resolved
    reset_settings_cache()


@pytest.fixture()
def database(settings) -> Database:
    db = Database(settings.database_path)
    db.initialise()
    return db


@pytest.fixture()
def email(settings) -> MockEmailSender:
    return MockEmailSender(settings.outbox_dir, attempts=3, base_delay=0)


@pytest.fixture()
def ctx(settings, database, email) -> ServiceContext:
    return build_context(
        settings=settings,
        db=database,
        email=email,
        sheets=MockSheetsStore(database),
    )


@pytest.fixture()
def submitted(ctx) -> dict[str, Any]:
    from flowpilot.services.applications import submit_application

    return submit_application(ctx, application_payload())
