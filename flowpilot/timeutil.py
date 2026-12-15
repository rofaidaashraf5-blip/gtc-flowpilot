"""Time helpers. Everything is stored in UTC ISO-8601 and rendered in the configured zone."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import get_settings


def now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def now_iso() -> str:
    return iso(now_utc())


def parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def local_zone() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def local_today() -> date:
    return now_utc().astimezone(local_zone()).date()


def week_bounds(reference: date | None = None) -> tuple[date, date]:
    """Return the Monday..Sunday bounds of the week containing ``reference``."""
    anchor = reference or local_today()
    monday = anchor - timedelta(days=anchor.weekday())
    return monday, monday + timedelta(days=6)


def days_ago(days: int) -> datetime:
    return now_utc() - timedelta(days=days)


def day_start_iso(day: date) -> str:
    """UTC instant for local midnight of ``day``."""
    local_midnight = datetime(day.year, day.month, day.day, tzinfo=local_zone())
    return iso(local_midnight)
