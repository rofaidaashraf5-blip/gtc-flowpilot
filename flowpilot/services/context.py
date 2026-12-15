"""Service context: one object holding the database and the three adapters."""

from __future__ import annotations

from dataclasses import dataclass

from ..adapters import build_ai_provider, build_email_sender, build_sheets_store
from ..adapters.base import AIProvider, EmailSender, SheetsStore
from ..config import Settings, get_settings
from ..db import Database, get_database
from ..logging_setup import configure_logging


@dataclass
class ServiceContext:
    settings: Settings
    db: Database
    ai: AIProvider
    email: EmailSender
    sheets: SheetsStore


def build_context(
    *,
    settings: Settings | None = None,
    db: Database | None = None,
    ai: AIProvider | None = None,
    email: EmailSender | None = None,
    sheets: SheetsStore | None = None,
) -> ServiceContext:
    resolved = settings or get_settings()
    configure_logging(resolved.log_level)
    database = db or get_database()
    return ServiceContext(
        settings=resolved,
        db=database,
        ai=ai or build_ai_provider(resolved),
        email=email or build_email_sender(resolved),
        sheets=sheets or build_sheets_store(resolved),
    )
