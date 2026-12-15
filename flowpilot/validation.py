"""Input validation and normalisation helpers."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()\-]{6,19}$")
NAME_RE = re.compile(r"^[A-Za-z\u0600-\u06FF][A-Za-z\u0600-\u06FF .'\-]{1,119}$")


class ValidationFailure(ValueError):
    """Raised when submitted data fails validation."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")


def clean_text(value: str, *, max_length: int) -> str:
    collapsed = re.sub(r"\s+", " ", (value or "").strip())
    if len(collapsed) > max_length:
        raise ValidationFailure("text", f"must be at most {max_length} characters")
    return collapsed


def normalise_email(value: str) -> str:
    email = (value or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ValidationFailure("email", "must be a valid email address")
    return email


def normalise_phone(value: str) -> str:
    phone = re.sub(r"\s+", " ", (value or "").strip())
    if not PHONE_RE.match(phone):
        raise ValidationFailure("phone", "must be a valid phone number")
    digits = re.sub(r"[^0-9]", "", phone)
    if len(digits) < 7:
        raise ValidationFailure("phone", "must contain at least 7 digits")
    return phone


def normalise_name(value: str) -> str:
    name = re.sub(r"\s+", " ", (value or "").strip())
    if not NAME_RE.match(name):
        raise ValidationFailure("full_name", "must be a plain name of 3-120 characters")
    return name


def normalise_url(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValidationFailure(field, "must be an http(s) URL")
    if " " in candidate:
        raise ValidationFailure(field, "must not contain spaces")
    return candidate


def dedupe_hash(email: str, track: str) -> str:
    """Stable hash used to block duplicate submissions for the same email and track."""
    payload = f"{email.strip().lower()}|{track.strip().lower()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
