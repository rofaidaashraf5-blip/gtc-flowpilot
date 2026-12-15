"""Routing applications to the three review queues by track."""

from __future__ import annotations

from typing import Any

from ..domain import QUEUES, STATUSES, TRACKS, queue_for_track, track_label
from ..logging_setup import get_logger
from ..timeutil import now_iso
from .applications import get_application
from .audit import workflow_run
from .context import ServiceContext

LOGGER = get_logger("routing")


def route_application(ctx: ServiceContext, application_id: str) -> dict[str, Any]:
    """Place an application in the review queue that belongs to its track."""
    record = get_application(ctx, application_id)
    queue = queue_for_track(record["track"])
    with workflow_run(ctx, "routing") as run:
        with ctx.db.transaction() as tx:
            tx.execute(
                "UPDATE applications SET review_queue = ?, updated_at = ? WHERE application_id = ?",
                (queue, now_iso(), application_id),
            )
            tx.execute(
                "INSERT INTO review_assignments (application_id, queue, assigned_at, state) "
                "VALUES (?, ?, ?, 'pending') ON CONFLICT(application_id, queue) DO NOTHING",
                (application_id, queue, now_iso()),
            )
        run.add_items()
        run.detail(application_id=application_id, queue=queue, track=record["track"])
    LOGGER.info("routed application_id=%s queue=%s", application_id, queue)
    return {
        "application_id": application_id,
        "track": record["track"],
        "track_label": track_label(record["track"]),
        "review_queue": queue,
    }


def queue_summary(ctx: ServiceContext) -> list[dict[str, Any]]:
    """Counts per review queue, broken down by the six statuses."""
    summary: list[dict[str, Any]] = []
    for code, track in TRACKS.items():
        rows = ctx.db.query(
            "SELECT status, COUNT(*) AS total FROM applications WHERE review_queue = ? "
            "GROUP BY status",
            (track.queue,),
        )
        counts = {status: 0 for status in STATUSES}
        for row in rows:
            counts[row["status"]] = row["total"]
        pending = ctx.db.scalar(
            "SELECT COUNT(*) FROM review_assignments WHERE queue = ? AND state = 'pending'",
            (track.queue,),
        )
        summary.append(
            {
                "queue": track.queue,
                "track": code,
                "track_label": track.label,
                "counts_by_status": counts,
                "total": sum(counts.values()),
                "awaiting_review": int(pending or 0),
            }
        )
    if {item["queue"] for item in summary} != set(QUEUES):
        raise RuntimeError("review queue configuration is inconsistent")
    return summary
