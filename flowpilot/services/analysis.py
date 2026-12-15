"""AI application analysis.

The analyzer produces a recommendation for a human reviewer. It never changes
an application status and never sends an applicant email.
"""

from __future__ import annotations

import json
from typing import Any

from ..adapters.base import AdapterError
from ..logging_setup import get_logger
from ..models import AnalysisResult
from ..timeutil import now_iso
from .applications import get_application, payload_from_record
from .audit import workflow_run
from .context import ServiceContext

LOGGER = get_logger("analysis")


def analyse_application(ctx: ServiceContext, application_id: str) -> dict[str, Any]:
    record = get_application(ctx, application_id)
    payload = payload_from_record(record)
    with workflow_run(ctx, "ai_analysis") as run:
        run.detail(application_id=application_id, provider=ctx.ai.provider_name)
        try:
            outcome = ctx.ai.analyze(payload)
        except AdapterError as exc:
            ctx.db.execute(
                "UPDATE applications SET analysis_status = 'failed', updated_at = ? "
                "WHERE application_id = ?",
                (now_iso(), application_id),
            )
            run.detail(attempts=exc.attempts)
            raise
        result: AnalysisResult = outcome.result
        ctx.db.execute(
            "INSERT INTO application_analysis (application_id, applicant_summary, technical_skills, "
            "relevant_experience, strengths, skill_gaps, track_relevance, "
            "suggested_interview_questions, review_recommendation, provider, model, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(application_id) DO UPDATE SET applicant_summary = excluded.applicant_summary, "
            "technical_skills = excluded.technical_skills, "
            "relevant_experience = excluded.relevant_experience, strengths = excluded.strengths, "
            "skill_gaps = excluded.skill_gaps, track_relevance = excluded.track_relevance, "
            "suggested_interview_questions = excluded.suggested_interview_questions, "
            "review_recommendation = excluded.review_recommendation, provider = excluded.provider, "
            "model = excluded.model, created_at = excluded.created_at",
            (
                application_id,
                result.applicant_summary,
                json.dumps(result.technical_skills),
                json.dumps(result.relevant_experience),
                json.dumps(result.strengths),
                json.dumps(result.skill_gaps),
                result.track_relevance,
                json.dumps(result.suggested_interview_questions),
                result.review_recommendation,
                outcome.provider,
                outcome.model,
                now_iso(),
            ),
        )
        ctx.db.execute(
            "UPDATE applications SET analysis_status = 'complete', ai_recommendation = ?, "
            "updated_at = ? WHERE application_id = ?",
            (result.review_recommendation, now_iso(), application_id),
        )
        run.add_items()
        run.detail(attempts=outcome.attempts, recommendation=result.review_recommendation)

    LOGGER.info(
        "analysis complete application_id=%s provider=%s relevance=%.2f recommendation=%s",
        application_id,
        outcome.provider,
        result.track_relevance,
        result.review_recommendation,
    )
    return {
        "application_id": application_id,
        "provider": outcome.provider,
        "model": outcome.model,
        "attempts": outcome.attempts,
        "analysis": result.model_dump(),
    }


def get_analysis(ctx: ServiceContext, application_id: str) -> dict[str, Any] | None:
    row = ctx.db.query_one(
        "SELECT * FROM application_analysis WHERE application_id = ?", (application_id,)
    )
    if row is None:
        return None
    record = dict(row)
    return {
        "application_id": record["application_id"],
        "applicant_summary": record["applicant_summary"],
        "technical_skills": json.loads(record["technical_skills"]),
        "relevant_experience": json.loads(record["relevant_experience"]),
        "strengths": json.loads(record["strengths"]),
        "skill_gaps": json.loads(record["skill_gaps"]),
        "track_relevance": record["track_relevance"],
        "suggested_interview_questions": json.loads(record["suggested_interview_questions"]),
        "review_recommendation": record["review_recommendation"],
        "provider": record["provider"],
        "model": record["model"],
        "created_at": record["created_at"],
    }


def analysis_counts(ctx: ServiceContext) -> dict[str, int]:
    rows = ctx.db.query(
        "SELECT review_recommendation AS recommendation, COUNT(*) AS total "
        "FROM application_analysis GROUP BY review_recommendation"
    )
    return {row["recommendation"]: row["total"] for row in rows}
