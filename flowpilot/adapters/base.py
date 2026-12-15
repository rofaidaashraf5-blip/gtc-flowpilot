"""Adapter interfaces shared by the mock and real implementations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..models import AnalysisResult


@dataclass(frozen=True)
class ApplicationPayload:
    """The facts an analyzer is allowed to see."""

    application_id: str
    full_name: str
    track: str
    university: str
    major: str
    graduation_year: int
    city: str
    technical_background: str
    project_experience: str
    motivation: str
    weekly_hours: int
    linkedin_url: str | None = None
    portfolio_url: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "application_id": self.application_id,
            "full_name": self.full_name,
            "track": self.track,
            "university": self.university,
            "major": self.major,
            "graduation_year": self.graduation_year,
            "city": self.city,
            "technical_background": self.technical_background,
            "project_experience": self.project_experience,
            "motivation": self.motivation,
            "weekly_hours": self.weekly_hours,
            "linkedin_url": self.linkedin_url,
            "portfolio_url": self.portfolio_url,
        }


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    body: str
    template_key: str
    application_id: str | None = None
    student_id: str | None = None
    status_change_id: int | None = None
    dedupe_key: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SendResult:
    provider: str
    reference: str
    state: str
    attempts: int


@dataclass(frozen=True)
class AnalysisOutcome:
    result: AnalysisResult
    provider: str
    model: str
    attempts: int


class AdapterError(RuntimeError):
    """Raised when an adapter fails after its retry budget is spent."""

    def __init__(self, label: str, message: str, attempts: int) -> None:
        self.label = label
        self.attempts = attempts
        super().__init__(f"{label} failed after {attempts} attempt(s): {message}")


@runtime_checkable
class AIProvider(Protocol):
    provider_name: str
    model_name: str

    def analyze(self, payload: ApplicationPayload) -> AnalysisOutcome:
        ...

    def summarize_report(self, metrics: dict[str, Any]) -> str:
        ...


@runtime_checkable
class EmailSender(Protocol):
    provider_name: str

    def send(self, message: EmailMessage) -> SendResult:
        ...


@runtime_checkable
class SheetsStore(Protocol):
    provider_name: str

    def mirror_application(self, row: dict[str, Any]) -> None:
        ...

    def update_application_status(self, application_id: str, status: str) -> None:
        ...

    def mirror_student(self, row: dict[str, Any]) -> None:
        ...

    def mirror_report(self, row: dict[str, Any]) -> None:
        ...
