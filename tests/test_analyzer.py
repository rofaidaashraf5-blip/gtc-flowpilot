"""The offline analyzer's contract, determinism and usefulness."""

from __future__ import annotations

from flowpilot.adapters.ai_offline import OfflineAIProvider
from flowpilot.adapters.base import ApplicationPayload
from flowpilot.domain import REVIEW_RECOMMENDATIONS
from flowpilot.models import AnalysisResult
from flowpilot.services.analysis import analyse_application, get_analysis
from flowpilot.services.applications import payload_from_record, submit_application
from tests.conftest import application_payload

CONTRACT_KEYS = {
    "applicant_summary",
    "technical_skills",
    "relevant_experience",
    "strengths",
    "skill_gaps",
    "track_relevance",
    "suggested_interview_questions",
    "review_recommendation",
}


def _payload(**overrides) -> ApplicationPayload:
    return ApplicationPayload(
        application_id="GTC-2026-AIA-0001",
        full_name=overrides.get("full_name", "Test Applicant"),
        track=overrides.get("track", "ai_automation"),
        university="Test University",
        major="Computer Science",
        graduation_year=2027,
        city="Cairo",
        technical_background=overrides.get(
            "technical_background",
            "I use Python and n8n workflows with REST API integrations, and I write SQL.",
        ),
        project_experience=overrides.get(
            "project_experience",
            "I built an automation that writes form answers to Google Sheets and saved 5 hours weekly.",
        ),
        motivation=overrides.get(
            "motivation",
            "I want to automate operations work with LLM prompts and workflow automation.",
        ),
        weekly_hours=overrides.get("weekly_hours", 15),
        portfolio_url=overrides.get("portfolio_url", "https://github.com/example"),
    )


def test_offline_provider_returns_exact_contract() -> None:
    outcome = OfflineAIProvider().analyze(_payload())
    dumped = outcome.result.model_dump()
    assert set(dumped.keys()) == CONTRACT_KEYS
    assert AnalysisResult.model_validate(dumped)
    assert isinstance(dumped["technical_skills"], list)
    assert isinstance(dumped["track_relevance"], float)
    assert 0.0 <= dumped["track_relevance"] <= 1.0
    assert dumped["review_recommendation"] in REVIEW_RECOMMENDATIONS


def test_analysis_is_deterministic() -> None:
    provider = OfflineAIProvider()
    first = provider.analyze(_payload()).result.model_dump()
    second = provider.analyze(_payload()).result.model_dump()
    assert first == second


def test_skills_are_extracted_from_the_written_answers() -> None:
    result = OfflineAIProvider().analyze(_payload()).result
    skills = {skill.lower() for skill in result.technical_skills}
    assert "python" in skills
    assert "sql" in skills
    assert "workflow automation" in skills


def test_strong_application_is_recommended_for_review() -> None:
    result = OfflineAIProvider().analyze(_payload()).result
    assert result.track_relevance >= 0.6
    assert result.review_recommendation == "advance_to_review"


def test_weak_application_reports_gaps() -> None:
    weak = _payload(
        technical_background="I studied statistics and use Excel for coursework.",
        project_experience="I made charts for a class presentation about survey data.",
        motivation="I want to learn more about how companies use data to decide things.",
        weekly_hours=5,
        portfolio_url=None,
    )
    result = OfflineAIProvider().analyze(weak).result
    assert result.track_relevance < 0.6
    assert result.skill_gaps
    assert result.review_recommendation in {"hold_for_clarification", "needs_more_evidence"}
    assert any("portfolio" in gap.lower() for gap in result.skill_gaps)


def test_interview_questions_reference_detected_skills() -> None:
    result = OfflineAIProvider().analyze(_payload()).result
    questions = " ".join(result.suggested_interview_questions).lower()
    assert "python" in questions or "api integration" in questions
    assert len(result.suggested_interview_questions) >= 3


def test_analyzer_never_accepts_or_rejects() -> None:
    result = OfflineAIProvider().analyze(_payload()).result
    assert result.review_recommendation not in {"accepted", "rejected"}


def test_service_stores_analysis_without_changing_status(ctx) -> None:
    submission = submit_application(ctx, application_payload())
    application_id = submission["application_id"]
    outcome = analyse_application(ctx, application_id)
    assert outcome["provider"] == "offline"
    stored = get_analysis(ctx, application_id)
    assert stored is not None
    assert stored["review_recommendation"] in REVIEW_RECOMMENDATIONS
    record = ctx.db.query_one(
        "SELECT status, analysis_status FROM applications WHERE application_id = ?",
        (application_id,),
    )
    assert record["status"] == "submitted"
    assert record["analysis_status"] == "complete"
    offer_emails = ctx.db.scalar(
        "SELECT COUNT(*) FROM emails WHERE template_key IN ('status_accepted', 'status_rejected')"
    )
    assert offer_emails == 0


def test_payload_from_record_carries_the_answers(ctx, submitted) -> None:
    record = ctx.db.query_one(
        "SELECT * FROM applications WHERE application_id = ?", (submitted["application_id"],)
    )
    payload = payload_from_record(dict(record))
    assert payload.track == "ai_automation"
    assert "Python" in payload.technical_background
