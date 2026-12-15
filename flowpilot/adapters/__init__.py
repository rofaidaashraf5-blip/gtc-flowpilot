"""Adapter factories.

Each external dependency sits behind an interface with two implementations: a
local mock (the default, so the demo runs offline) and a real one. The real
implementations are written to be used with credentials; they are never
exercised in this repository's demo run.
"""

from __future__ import annotations

from ..config import Settings, get_settings
from .ai_offline import OfflineAIProvider
from .ai_openai import OpenAIAIProvider
from .base import AIProvider, EmailSender, SheetsStore
from .email_gmail import GmailEmailSender
from .email_mock import MockEmailSender
from .sheets_google import GoogleSheetsStore
from .sheets_mock import MockSheetsStore


def build_ai_provider(settings: Settings | None = None) -> AIProvider:
    resolved = settings or get_settings()
    if resolved.ai_provider == "openai":
        return OpenAIAIProvider(
            api_key=resolved.openai_api_key,
            model=resolved.openai_model,
            base_url=resolved.openai_base_url,
            attempts=resolved.retry_attempts,
            base_delay=resolved.retry_base_delay_seconds,
        )
    if resolved.ai_provider != "offline":
        raise ValueError(f"unknown FLOWPILOT_AI_PROVIDER: {resolved.ai_provider}")
    return OfflineAIProvider()


def build_email_sender(settings: Settings | None = None) -> EmailSender:
    resolved = settings or get_settings()
    if resolved.email_provider == "gmail":
        return GmailEmailSender(
            credentials_path=resolved.gmail_credentials_path,
            sender=resolved.gmail_sender,
            delegated_user=resolved.gmail_delegated_user,
            attempts=resolved.retry_attempts,
            base_delay=resolved.retry_base_delay_seconds,
        )
    if resolved.email_provider != "mock":
        raise ValueError(f"unknown FLOWPILOT_EMAIL_PROVIDER: {resolved.email_provider}")
    return MockEmailSender(
        outbox_dir=resolved.outbox_dir,
        attempts=resolved.retry_attempts,
        base_delay=resolved.retry_base_delay_seconds,
    )


def build_sheets_store(settings: Settings | None = None) -> SheetsStore:
    resolved = settings or get_settings()
    if resolved.sheets_provider == "google":
        return GoogleSheetsStore(
            spreadsheet_id=resolved.sheets_spreadsheet_id,
            credentials_path=resolved.sheets_credentials_path,
            attempts=resolved.retry_attempts,
            base_delay=resolved.retry_base_delay_seconds,
        )
    if resolved.sheets_provider != "mock":
        raise ValueError(f"unknown FLOWPILOT_SHEETS_PROVIDER: {resolved.sheets_provider}")
    return MockSheetsStore()


__all__ = [
    "AIProvider",
    "EmailSender",
    "SheetsStore",
    "build_ai_provider",
    "build_email_sender",
    "build_sheets_store",
]
