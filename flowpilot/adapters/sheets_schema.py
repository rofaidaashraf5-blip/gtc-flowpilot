"""The spreadsheet schema mirrored by both Sheets adapters."""

from __future__ import annotations

from typing import Any

APPLICATIONS_SHEET = "Applications"
STUDENTS_SHEET = "Students"
REPORTS_SHEET = "WeeklyReports"

APPLICATION_COLUMNS: tuple[str, ...] = (
    "application_id",
    "full_name",
    "email",
    "phone",
    "track",
    "university",
    "major",
    "graduation_year",
    "city",
    "linkedin_url",
    "portfolio_url",
    "weekly_hours",
    "status",
    "review_queue",
    "analysis_status",
    "ai_recommendation",
    "created_at",
)

STUDENT_COLUMNS: tuple[str, ...] = (
    "student_id",
    "full_name",
    "email",
    "track",
    "cohort",
    "enrolled_at",
    "status",
)

REPORT_COLUMNS: tuple[str, ...] = (
    "report_code",
    "week_start",
    "week_end",
    "applications_total",
    "applications_new_this_week",
    "shortlist_rate",
    "acceptance_rate",
    "attendance_rate",
    "assignment_submission_rate",
    "created_at",
)


def order_row(columns: tuple[str, ...], row: dict[str, Any]) -> dict[str, Any]:
    """Project a record onto the sheet's column order, filling blanks for missing keys."""
    ordered: dict[str, Any] = {}
    for column in columns:
        value = row.get(column)
        ordered[column] = "" if value is None else value
    return ordered
