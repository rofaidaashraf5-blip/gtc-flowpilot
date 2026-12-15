"""Environment-driven configuration for GTC FlowPilot.

Every value comes from an environment variable, optionally seeded from a local
``.env`` file that is git-ignored. No secret is hardcoded in this repository.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE = REPO_ROOT / "data" / "flowpilot.db"


def load_env_file(path: str | Path | None = None) -> None:
    """Load ``KEY=VALUE`` pairs from a .env file without overriding real env vars."""
    candidate = Path(path) if path is not None else REPO_ROOT / ".env"
    if not candidate.is_file():
        return
    for raw_line in candidate.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        cleaned = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), cleaned)


def _text(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _number(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _decimal(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """Resolved runtime settings."""

    database_path: str
    ai_provider: str
    email_provider: str
    sheets_provider: str
    openai_api_key: str
    openai_model: str
    openai_base_url: str
    gmail_credentials_path: str
    gmail_sender: str
    gmail_delegated_user: str
    sheets_spreadsheet_id: str
    sheets_credentials_path: str
    reviewer_key: str
    admin_key: str
    api_base_url: str
    retry_attempts: int
    retry_base_delay_seconds: float
    outbox_dir: str
    report_recipient: str
    log_level: str
    timezone: str
    seed: int = field(default=20260101)

    # -- derived helpers -------------------------------------------------
    @property
    def ai_ready(self) -> bool:
        return self.ai_provider == "offline" or bool(self.openai_api_key)

    @property
    def email_ready(self) -> bool:
        return self.email_provider == "mock" or bool(
            self.gmail_credentials_path and self.gmail_sender
        )

    @property
    def sheets_ready(self) -> bool:
        return self.sheets_provider == "mock" or bool(
            self.sheets_spreadsheet_id and self.sheets_credentials_path
        )

    def runtime_status(self) -> dict[str, object]:
        """Describe which integration paths are actually wired, for /health and the dashboard."""
        return {
            "ai_provider": self.ai_provider,
            "ai_ready": self.ai_ready,
            "email_provider": self.email_provider,
            "email_ready": self.email_ready,
            "sheets_provider": self.sheets_provider,
            "sheets_ready": self.sheets_ready,
            "database_path": self.database_path,
            "timezone": self.timezone,
        }


_CACHED: Settings | None = None


def get_settings(refresh: bool = False) -> Settings:
    """Return the process settings, reading the environment once."""
    global _CACHED
    if _CACHED is not None and not refresh:
        return _CACHED
    if refresh:
        load_env_file()
    database = _text("FLOWPILOT_DATABASE_PATH") or str(DEFAULT_DATABASE)
    settings = Settings(
        database_path=database,
        ai_provider=_text("FLOWPILOT_AI_PROVIDER", "offline").lower(),
        email_provider=_text("FLOWPILOT_EMAIL_PROVIDER", "mock").lower(),
        sheets_provider=_text("FLOWPILOT_SHEETS_PROVIDER", "mock").lower(),
        openai_api_key=_text("FLOWPILOT_OPENAI_API_KEY"),
        openai_model=_text("FLOWPILOT_OPENAI_MODEL", "gpt-4o-mini"),
        openai_base_url=_text("FLOWPILOT_OPENAI_BASE_URL", "https://api.openai.com/v1"),
        gmail_credentials_path=_text("FLOWPILOT_GMAIL_CREDENTIALS_PATH"),
        gmail_sender=_text("FLOWPILOT_GMAIL_SENDER"),
        gmail_delegated_user=_text("FLOWPILOT_GMAIL_DELEGATED_USER"),
        sheets_spreadsheet_id=_text("FLOWPILOT_SHEETS_SPREADSHEET_ID"),
        sheets_credentials_path=_text("FLOWPILOT_SHEETS_CREDENTIALS_PATH"),
        reviewer_key=_text("FLOWPILOT_REVIEWER_KEY", "reviewer-local-key"),
        admin_key=_text("FLOWPILOT_ADMIN_KEY", "admin-local-key"),
        api_base_url=_text("FLOWPILOT_API_BASE_URL", "http://127.0.0.1:8000"),
        retry_attempts=_number("FLOWPILOT_RETRY_ATTEMPTS", 3),
        retry_base_delay_seconds=_decimal("FLOWPILOT_RETRY_BASE_DELAY_SECONDS", 0.2),
        outbox_dir=_text("FLOWPILOT_OUTBOX_DIR", str(REPO_ROOT / "outbox")),
        report_recipient=_text("FLOWPILOT_REPORT_RECIPIENT", "operations@gtc.example"),
        log_level=_text("FLOWPILOT_LOG_LEVEL", "INFO").upper(),
        timezone=_text("FLOWPILOT_TIMEZONE", "Africa/Cairo"),
        seed=_number("FLOWPILOT_SEED", 20260101),
    )
    _CACHED = settings
    return settings


def reset_settings_cache() -> None:
    """Drop the cached settings (used by tests that change the environment)."""
    global _CACHED
    _CACHED = None
