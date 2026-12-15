"""OpenAI analyzer implementation.

Requires ``FLOWPILOT_OPENAI_API_KEY``. This path is written for real use but was
never executed in this repository's demo run, because no OpenAI key exists in
the build environment. See the README's status table.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from ..domain import TRACKS
from ..models import AnalysisResult
from .base import AnalysisOutcome, ApplicationPayload
from .resilience import call_with_retries

SYSTEM_PROMPT = (
    "You analyze internship applications for GTC, a technology education company. "
    "Read the applicant's free-text answers and return strictly the requested JSON. "
    "You never accept or reject an applicant: you only recommend whether a human "
    "reviewer should advance, hold, or request more evidence."
)

ANALYSIS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "applicant_summary",
        "technical_skills",
        "relevant_experience",
        "strengths",
        "skill_gaps",
        "track_relevance",
        "suggested_interview_questions",
        "review_recommendation",
    ],
    "properties": {
        "applicant_summary": {"type": "string"},
        "technical_skills": {"type": "array", "items": {"type": "string"}},
        "relevant_experience": {"type": "array", "items": {"type": "string"}},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "skill_gaps": {"type": "array", "items": {"type": "string"}},
        "track_relevance": {"type": "number", "minimum": 0, "maximum": 1},
        "suggested_interview_questions": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
        },
        "review_recommendation": {
            "type": "string",
            "enum": ["advance_to_review", "hold_for_clarification", "needs_more_evidence"],
        },
    },
}


class OpenAIAIProvider:
    """Analyzer backed by the OpenAI chat completions API with a JSON schema."""

    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        attempts: int = 3,
        base_delay: float = 0.2,
        timeout: float = 45.0,
    ) -> None:
        if not api_key:
            raise RuntimeError(
                "FLOWPILOT_AI_PROVIDER=openai requires FLOWPILOT_OPENAI_API_KEY to be set"
            )
        self.api_key = api_key
        self.model_name = model
        self.base_url = base_url.rstrip("/")
        self.attempts = attempts
        self.base_delay = base_delay
        self.timeout = timeout

    # -- HTTP plumbing ---------------------------------------------------
    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = httpx.post(
            f"{self.base_url}{path}",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=self.timeout,
        )
        if response.status_code >= 500 or response.status_code == 429:
            raise RuntimeError(f"OpenAI transient error {response.status_code}")
        if response.status_code >= 400:
            raise RuntimeError(f"OpenAI rejected the request: {response.status_code} {response.text[:200]}")
        return response.json()

    def _complete(self, messages: list[dict[str, str]], schema: dict[str, Any] | None) -> str:
        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "temperature": 0.2,
        }
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "application_analysis", "strict": True, "schema": schema},
            }
        body = self._post("/chat/completions", payload)
        try:
            return body["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError) as exc:
            raise RuntimeError("OpenAI response did not contain a message") from exc

    # -- protocol --------------------------------------------------------
    def analyze(self, payload: ApplicationPayload) -> AnalysisOutcome:
        track = TRACKS[payload.track]
        user_prompt = (
            f"Track: {track.label}\n"
            f"Core skills for this track: {', '.join(track.core_skills)}\n"
            f"University: {payload.university}\nMajor: {payload.major}\n"
            f"Graduation year: {payload.graduation_year}\n"
            f"Weekly availability: {payload.weekly_hours} hours\n"
            f"Technical background:\n{payload.technical_background}\n\n"
            f"Project experience:\n{payload.project_experience}\n\n"
            f"Motivation:\n{payload.motivation}\n"
        )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        def _attempt() -> AnalysisResult:
            content = self._complete(messages, ANALYSIS_SCHEMA)
            parsed = json.loads(content)
            return AnalysisResult.model_validate(parsed)

        result, attempts = call_with_retries(
            _attempt,
            label="openai.analyze",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )
        return AnalysisOutcome(
            result=result, provider=self.provider_name, model=self.model_name, attempts=attempts
        )

    def summarize_report(self, metrics: dict[str, Any]) -> str:
        messages = [
            {
                "role": "system",
                "content": (
                    "You write the weekly operations narrative for a technology education "
                    "company. Use only the metrics supplied, keep it to five sentences, and "
                    "never claim a decision was made by the model."
                ),
            },
            {"role": "user", "content": json.dumps(metrics, indent=2, sort_keys=True)},
        ]

        def _attempt() -> str:
            text = self._complete(messages, None).strip()
            if not text:
                raise RuntimeError("empty summary returned")
            return text

        summary, _ = call_with_retries(
            _attempt,
            label="openai.summarize_report",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )
        return summary
