"""Domain constants: tracks, review queues, statuses, templates and metrics keys."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    code: str
    label: str
    queue: str
    core_skills: tuple[str, ...]
    keywords: tuple[str, ...]
    scenario_question: str


TRACKS: dict[str, Track] = {
    "ai_automation": Track(
        code="ai_automation",
        label="AI Automation",
        queue="review_queue_ai_automation",
        core_skills=(
            "python",
            "api_integration",
            "llm_prompting",
            "workflow_automation",
            "sql",
            "data_analysis",
        ),
        keywords=(
            "automation",
            "automate",
            "workflow",
            "llm",
            "prompt",
            "agent",
            "chatbot",
            "api",
            "integration",
            "no-code",
            "n8n",
            "zapier",
        ),
        scenario_question=(
            "Design an automation that reads internship applications from a form, "
            "scores them with a model, and routes them to reviewers. Which failure "
            "modes would you guard against first?"
        ),
    ),
    "data_analytics": Track(
        code="data_analytics",
        label="Data Analytics",
        queue="review_queue_data_analytics",
        core_skills=("sql", "python", "data_analysis", "data_visualisation", "excel"),
        keywords=(
            "dashboard",
            "report",
            "metrics",
            "kpi",
            "analytics",
            "insight",
            "dataset",
            "visualisation",
            "visualization",
            "pandas",
        ),
        scenario_question=(
            "A weekly operations report shows a sudden drop in applications for one "
            "track. Walk through how you would confirm whether it is a data problem "
            "or a real drop."
        ),
    ),
    "web_development": Track(
        code="web_development",
        label="Web Development",
        queue="review_queue_web_development",
        core_skills=(
            "javascript",
            "html_css",
            "react",
            "api_integration",
            "sql",
            "testing",
        ),
        keywords=(
            "frontend",
            "front-end",
            "backend",
            "back-end",
            "web app",
            "responsive",
            "ui",
            "deploy",
            "database",
            "rest",
        ),
        scenario_question=(
            "You are asked to add an application status page to an existing admin "
            "site. Describe how you would structure the data flow and what you would "
            "test before shipping."
        ),
    ),
}

TRACK_CODES: dict[str, str] = {
    "ai_automation": "AIA",
    "data_analytics": "DAT",
    "web_development": "WEB",
}

QUEUES: tuple[str, ...] = tuple(track.queue for track in TRACKS.values())

STATUSES: tuple[str, ...] = (
    "submitted",
    "under_review",
    "shortlisted",
    "interview_scheduled",
    "accepted",
    "rejected",
)

# Status changes are human decisions only. The machine refuses anything else.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "submitted": frozenset({"under_review", "rejected"}),
    "under_review": frozenset({"shortlisted", "rejected"}),
    "shortlisted": frozenset({"interview_scheduled", "rejected"}),
    "interview_scheduled": frozenset({"accepted", "rejected"}),
    "accepted": frozenset(),
    "rejected": frozenset(),
}

HUMAN_ROLES: frozenset[str] = frozenset({"reviewer", "admin"})

# Templates that may only be sent by a human status change.
OFFER_TEMPLATES: frozenset[str] = frozenset({"status_accepted", "status_rejected"})

STATUS_TEMPLATE_KEYS: dict[str, str] = {
    "under_review": "status_under_review",
    "shortlisted": "status_shortlisted",
    "interview_scheduled": "status_interview_scheduled",
    "accepted": "status_accepted",
    "rejected": "status_rejected",
}

REVIEW_RECOMMENDATIONS: frozenset[str] = frozenset(
    {"advance_to_review", "hold_for_clarification", "needs_more_evidence"}
)

ATTENDANCE_STATES: frozenset[str] = frozenset({"present", "absent", "excused"})

METRIC_KEYS: tuple[str, ...] = (
    "applications_total",
    "applications_new_this_week",
    "applications_by_track",
    "applications_by_status",
    "review_backlog",
    "shortlisted_total",
    "shortlist_rate",
    "accepted_total",
    "acceptance_rate",
    "rejected_total",
    "ai_recommendation_mix",
    "top_skills_detected",
    "students_active",
    "students_inactive",
    "attendance_rate",
    "assignment_submission_rate",
    "assignments_overdue",
    "average_progress_percent",
    "emails_sent_this_week",
    "workflow_failures_this_week",
)


def track_label(code: str) -> str:
    track = TRACKS.get(code)
    return track.label if track else code


def queue_for_track(code: str) -> str:
    track = TRACKS.get(code)
    if track is None:
        raise KeyError(f"unknown track: {code}")
    return track.queue
