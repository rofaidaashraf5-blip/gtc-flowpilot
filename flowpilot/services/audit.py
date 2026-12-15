"""Workflow run log.

Every pipeline step writes one row: state, timings, items processed and a
non-personal error string. Details hold identifiers and counters only, never
applicant names, emails or free-text answers.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from ..logging_setup import get_logger
from ..timeutil import now_iso
from .context import ServiceContext

LOGGER = get_logger("audit")


class RunRecorder:
    """Mutable handle for the run row created by :func:`workflow_run`."""

    def __init__(self, ctx: ServiceContext, row_id: int, workflow: str, run_ref: str) -> None:
        self.ctx = ctx
        self.row_id = row_id
        self.workflow = workflow
        self.run_ref = run_ref
        self.items_processed = 0
        self.details: dict[str, Any] = {}
        self.state = "running"
        self.error: str | None = None

    def add_items(self, count: int = 1) -> None:
        self.items_processed += count

    def detail(self, **values: Any) -> None:
        self.details.update(values)


@contextmanager
def workflow_run(
    ctx: ServiceContext, workflow: str, *, details: dict[str, Any] | None = None
) -> Iterator[RunRecorder]:
    """Record a workflow execution, marking it failed if the block raises."""
    run_ref = uuid.uuid4().hex[:12]
    started = now_iso()
    row_id = ctx.db.execute(
        "INSERT INTO workflow_runs (workflow, run_ref, state, started_at, items_processed, details) "
        "VALUES (?, ?, ?, ?, 0, ?)",
        (workflow, run_ref, "running", started, json.dumps(details or {})),
    )
    recorder = RunRecorder(ctx, row_id, workflow, run_ref)
    if details:
        recorder.details.update(details)
    LOGGER.info("workflow start workflow=%s run_ref=%s", workflow, run_ref)
    try:
        yield recorder
    except Exception as exc:
        recorder.state = "failed"
        recorder.error = f"{type(exc).__name__}: {exc}"[:500]
        _finish(ctx, recorder)
        LOGGER.error("workflow failed workflow=%s run_ref=%s error=%s", workflow, run_ref, recorder.error)
        raise
    else:
        recorder.state = "success"
        _finish(ctx, recorder)
        LOGGER.info(
            "workflow success workflow=%s run_ref=%s items=%s",
            workflow,
            run_ref,
            recorder.items_processed,
        )


def _finish(ctx: ServiceContext, recorder: RunRecorder) -> None:
    ctx.db.execute(
        "UPDATE workflow_runs SET state = ?, finished_at = ?, items_processed = ?, error = ?, "
        "details = ? WHERE id = ?",
        (
            recorder.state,
            now_iso(),
            recorder.items_processed,
            recorder.error,
            json.dumps(recorder.details, default=str),
            recorder.row_id,
        ),
    )


def record_failure(ctx: ServiceContext, workflow: str, message: str, **details: Any) -> None:
    """Log a failed step that is not raised to the caller."""
    stamp = now_iso()
    ctx.db.execute(
        "INSERT INTO workflow_runs (workflow, run_ref, state, started_at, finished_at, "
        "items_processed, error, details) VALUES (?, ?, 'failed', ?, ?, 0, ?, ?)",
        (
            workflow,
            uuid.uuid4().hex[:12],
            stamp,
            stamp,
            message[:500],
            json.dumps(details, default=str),
        ),
    )
    LOGGER.error("workflow failure recorded workflow=%s error=%s", workflow, message[:200])


def recent_runs(ctx: ServiceContext, limit: int = 25) -> list[dict[str, Any]]:
    rows = ctx.db.query(
        "SELECT workflow, run_ref, state, started_at, finished_at, items_processed, error, details "
        "FROM workflow_runs ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    return [
        {
            "workflow": row["workflow"],
            "run_ref": row["run_ref"],
            "state": row["state"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "items_processed": row["items_processed"],
            "error": row["error"],
            "details": json.loads(row["details"]) if row["details"] else {},
        }
        for row in rows
    ]
