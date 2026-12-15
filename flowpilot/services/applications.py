"""Application intake: validation, duplicate protection, identifier allocation, storage."""

from __future__ import annotations

import sqlite3
from typing import Any

from ..adapters.base import ApplicationPayload, EmailMessage
from ..domain import queue_for_track, track_label
from ..ids import next_application_id
from ..logging_setup import get_logger
from ..models import ApplicationCreate
from ..timeutil import local_today, now_iso
from ..validation import dedupe_hash
from .audit import workflow_run
from .communication import render, send_email
from .context import ServiceContext
from .errors import DuplicateApplication, NotFound

LOGGER = get_logger("applications")

APPLICATION_FIELDS = (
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
    "technical_background",
    "project_experience",
    "motivation",
    "weekly_hours",
    "heard_about",
    "status",
    "review_queue",
    "analysis_status",
    "ai_recommendation",
    "created_at",
    "updated_at",
)


def get_application(ctx: ServiceContext, application_id: str) -> dict[str, Any]:
    row = ctx.db.query_one("SELECT * FROM applications WHERE application_id = ?", (application_id,))
    if row is None:
        raise NotFound("application", application_id)
    return dict(row)


def list_applications(
    ctx: ServiceContext,
    *,
    status: str | None = None,
    track: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if track:
        clauses.append("track = ?")
        params.append(track)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = ctx.db.query(
        f"SELECT * FROM applications {where} ORDER BY id DESC LIMIT ?",
        (*params, max(1, min(limit, 500))),
    )
    return [dict(row) for row in rows]


def payload_from_record(record: dict[str, Any]) -> ApplicationPayload:
    return ApplicationPayload(
        application_id=record["application_id"],
        full_name=record["full_name"],
        track=record["track"],
        university=record["university"],
        major=record["major"],
        graduation_year=int(record["graduation_year"]),
        city=record["city"],
        technical_background=record["technical_background"],
        project_experience=record["project_experience"],
        motivation=record["motivation"],
        weekly_hours=int(record["weekly_hours"]),
        linkedin_url=record["linkedin_url"],
        portfolio_url=record["portfolio_url"],
    )


def submit_application(ctx: ServiceContext, application: ApplicationCreate) -> dict[str, Any]:
    """Validate, de-duplicate, store, mirror and acknowledge one application."""
    digest = dedupe_hash(application.email, application.track)
    existing = ctx.db.query_one(
        "SELECT application_id FROM applications WHERE dedupe_hash = ?", (digest,)
    )
    if existing is not None:
        raise DuplicateApplication(existing["application_id"])

    with workflow_run(ctx, "application_submission") as run:
        stamp = now_iso()
        year = local_today().year
        try:
            with ctx.db.transaction() as tx:
                application_id = next_application_id(ctx.db, application.track, year, connection=tx)
                tx.execute(
                    "INSERT INTO applications (application_id, full_name, email, phone, track, "
                    "university, major, graduation_year, city, linkedin_url, portfolio_url, "
                    "technical_background, project_experience, motivation, weekly_hours, "
                    "heard_about, status, review_queue, analysis_status, ai_recommendation, "
                    "dedupe_hash, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'submitted', ?, "
                    "'pending', NULL, ?, ?, ?)",
                    (
                        application_id,
                        application.full_name,
                        application.email,
                        application.phone,
                        application.track,
                        application.university,
                        application.major,
                        application.graduation_year,
                        application.city,
                        application.linkedin_url,
                        application.portfolio_url,
                        application.technical_background,
                        application.project_experience,
                        application.motivation,
                        application.weekly_hours,
                        application.heard_about,
                        queue_for_track(application.track),
                        digest,
                        stamp,
                        stamp,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            existing = ctx.db.query_one(
                "SELECT application_id FROM applications WHERE dedupe_hash = ? OR "
                "(email = ? AND track = ?)",
                (digest, application.email, application.track),
            )
            if existing is not None:
                raise DuplicateApplication(existing["application_id"]) from exc
            raise

        record = get_application(ctx, application_id)
        run.add_items()
        run.detail(application_id=application_id, track=application.track)

        ctx.sheets.mirror_application(record)

        subject, body = render(
            "application_received",
            {
                "first_name": application.full_name.split()[0],
                "application_id": application_id,
                "track_label": track_label(application.track),
            },
        )
        outcome = send_email(
            ctx,
            EmailMessage(
                to=application.email,
                subject=subject,
                body=body,
                template_key="application_received",
                application_id=application_id,
                meta={"track": application.track},
            ),
        )
        run.detail(confirmation_email=outcome.state)

    LOGGER.info("application stored application_id=%s track=%s", application_id, application.track)
    return {
        "application_id": application_id,
        "status": "submitted",
        "track": application.track,
        "review_queue": queue_for_track(application.track),
        "confirmation_email": outcome.state,
        "created_at": stamp,
    }


def applications_for_queue(ctx: ServiceContext, queue: str) -> list[dict[str, Any]]:
    rows = ctx.db.query(
        "SELECT * FROM applications WHERE review_queue = ? ORDER BY id DESC", (queue,)
    )
    return [dict(row) for row in rows]
