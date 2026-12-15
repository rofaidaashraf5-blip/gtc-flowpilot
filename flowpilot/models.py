"""Pydantic models: the API contract and the analyzer output contract."""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .domain import REVIEW_RECOMMENDATIONS, STATUSES, TRACKS
from .validation import (
    EMAIL_RE,
    PHONE_RE,
    ValidationFailure,
    normalise_url,
)


class ApplicationCreate(BaseModel):
    """The internship application form, field for field."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    full_name: str = Field(min_length=3, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    phone: str = Field(min_length=7, max_length=32)
    track: str
    university: str = Field(min_length=2, max_length=160)
    major: str = Field(min_length=2, max_length=160)
    graduation_year: int = Field(ge=2020, le=2035)
    city: str = Field(min_length=2, max_length=80)
    linkedin_url: str | None = Field(default=None, max_length=300)
    portfolio_url: str | None = Field(default=None, max_length=300)
    technical_background: str = Field(min_length=30, max_length=4000)
    project_experience: str = Field(min_length=30, max_length=4000)
    motivation: str = Field(min_length=30, max_length=4000)
    weekly_hours: int = Field(ge=1, le=40)
    heard_about: str | None = Field(default=None, max_length=80)
    consent: bool = True

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str) -> str:
        if not EMAIL_RE.match(value.strip().lower()):
            raise ValueError("must be a valid email address")
        return value.strip().lower()

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, value: str) -> str:
        candidate = re.sub(r"\s+", " ", value.strip())
        if not PHONE_RE.match(candidate):
            raise ValueError("must be a valid phone number")
        if len(re.sub(r"[^0-9]", "", candidate)) < 7:
            raise ValueError("must contain at least 7 digits")
        return candidate

    @field_validator("track")
    @classmethod
    def _check_track(cls, value: str) -> str:
        code = value.strip().lower()
        if code not in TRACKS:
            raise ValueError(f"must be one of: {', '.join(sorted(TRACKS))}")
        return code

    @field_validator("linkedin_url")
    @classmethod
    def _check_linkedin(cls, value: str | None) -> str | None:
        return normalise_url(value, "linkedin_url")

    @field_validator("portfolio_url")
    @classmethod
    def _check_portfolio(cls, value: str | None) -> str | None:
        return normalise_url(value, "portfolio_url")

    @field_validator("consent")
    @classmethod
    def _check_consent(cls, value: bool) -> bool:
        if not value:
            raise ValueError("consent is required to process the application")
        return value

    @model_validator(mode="after")
    def _check_free_text(self) -> "ApplicationCreate":
        for field in ("technical_background", "project_experience", "motivation"):
            text = getattr(self, field)
            if len(text.split()) < 5:
                raise ValueError(f"{field} must contain at least 5 words")
        return self


class AnalysisResult(BaseModel):
    """The analyzer output contract: exactly these eight keys, nothing else."""

    model_config = ConfigDict(extra="forbid")

    applicant_summary: str = Field(min_length=1, max_length=1200)
    technical_skills: list[str]
    relevant_experience: list[str]
    strengths: list[str]
    skill_gaps: list[str]
    track_relevance: float = Field(ge=0.0, le=1.0)
    suggested_interview_questions: list[str]
    review_recommendation: str

    @field_validator("review_recommendation")
    @classmethod
    def _check_recommendation(cls, value: str) -> str:
        if value not in REVIEW_RECOMMENDATIONS:
            raise ValueError(
                "must be one of: " + ", ".join(sorted(REVIEW_RECOMMENDATIONS))
            )
        return value

    @field_validator("suggested_interview_questions")
    @classmethod
    def _check_questions(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("must contain at least one interview question")
        return value


class StatusChangeRequest(BaseModel):
    """A human status decision."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    to_status: str
    actor: str = Field(min_length=2, max_length=80)
    note: str = Field(min_length=5, max_length=500)

    @field_validator("to_status")
    @classmethod
    def _check_status(cls, value: str) -> str:
        code = value.strip().lower()
        if code not in STATUSES:
            raise ValueError(f"must be one of: {', '.join(STATUSES)}")
        return code


class StudentEnrolment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    application_id: str
    cohort: str = Field(min_length=2, max_length=40)


class AttendanceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    student_id: str
    session_date: date
    session_topic: str = Field(min_length=2, max_length=120)
    state: str

    @field_validator("state")
    @classmethod
    def _check_state(cls, value: str) -> str:
        allowed = {"present", "absent", "excused"}
        code = value.strip().lower()
        if code not in allowed:
            raise ValueError("must be one of: absent, excused, present")
        return code


class AssignmentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    student_id: str
    assignment_code: str = Field(min_length=2, max_length=40)
    title: str = Field(min_length=2, max_length=160)
    due_date: date


class AssignmentSubmission(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    student_id: str
    assignment_code: str
    submitted_at: date | None = None
    grade: float | None = Field(default=None, ge=0, le=100)


class ReportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    week_start: date | None = None
    email_to: str | None = None

    @field_validator("email_to")
    @classmethod
    def _check_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        candidate = value.strip().lower()
        if not EMAIL_RE.match(candidate):
            raise ValueError("must be a valid email address")
        return candidate


def as_validation_error(exc: ValidationFailure) -> dict[str, str]:
    return {"field": exc.field, "message": exc.message}
