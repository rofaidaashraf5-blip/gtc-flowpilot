"""FastAPI backend.

Public surface: the application form and the health check. Everything that
reads or writes applicant data requires an API key, which maps to a role:
``reviewer`` for review work, ``admin`` for jobs and report generation.

Status changes and report generation are the only writes that carry authority;
both are role checked here and again in the service layer.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Deque, Iterator

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from ..config import REPO_ROOT, get_settings
from ..db import get_database
from ..domain import QUEUES, STATUSES, TRACKS
from ..models import (
    ApplicationCreate,
    AssignmentCreate,
    AssignmentSubmission,
    AttendanceCreate,
    ReportRequest,
    StatusChangeRequest,
    StudentEnrolment,
)
from ..services.analysis import analyse_application, get_analysis
from ..services.applications import get_application, list_applications, submit_application
from ..services.audit import recent_runs
from ..services.context import ServiceContext, build_context
from ..services.errors import (
    DuplicateApplication,
    FlowPilotError,
    InvalidTransition,
    NotAuthorised,
    NotFound,
    RuleViolation,
)
from ..services.monitoring import (
    create_assignment,
    enrol_student,
    record_attendance,
    record_submission,
    run_deadline_reminders,
    run_inactivity_detection,
    run_overdue_notices,
    student_overview,
    student_progress,
)
from ..services.reporting import compute_weekly_metrics, generate_weekly_report, get_report, list_reports
from ..services.routing import queue_summary, route_application
from ..services.status import change_status, status_history

STATIC_DIR = Path(__file__).parent / "static"
SUBMISSION_LIMIT = 10
SUBMISSION_WINDOW_SECONDS = 3600


@asynccontextmanager
async def lifespan(app: FastAPI) -> Iterator[None]:
    get_database()
    app.state.ctx = build_context()
    yield


app = FastAPI(
    title="GTC FlowPilot",
    version="1.0.0",
    description="Operations automation for the GTC internship journey.",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_submission_log: dict[str, Deque[float]] = defaultdict(deque)


def get_ctx(request: Request) -> ServiceContext:
    return request.app.state.ctx


def _role_for_key(key: str | None) -> str | None:
    settings = get_settings()
    if not key:
        return None
    if key == settings.admin_key:
        return "admin"
    if key == settings.reviewer_key:
        return "reviewer"
    return None


def require_role(*allowed: str):
    """Dependency factory: authenticate the API key and check the role."""

    def dependency(x_api_key: str | None = Header(default=None)) -> str:
        role = _role_for_key(x_api_key)
        if role is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="a valid X-API-Key header is required",
            )
        if role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"role {role} cannot perform this action",
            )
        return role

    return dependency


@app.exception_handler(NotFound)
async def _not_found(_: Request, exc: NotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(DuplicateApplication)
async def _duplicate(_: Request, exc: DuplicateApplication) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": str(exc), "existing_application_id": exc.existing_application_id},
    )


@app.exception_handler(InvalidTransition)
async def _invalid(_: Request, exc: InvalidTransition) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": str(exc), "current_status": exc.current, "requested": exc.requested},
    )


@app.exception_handler(NotAuthorised)
async def _unauthorised(_: Request, exc: NotAuthorised) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(RuleViolation)
async def _rule(_: Request, exc: RuleViolation) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(FlowPilotError)
async def _generic(_: Request, exc: FlowPilotError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    """Public health check. No applicant data is exposed here."""
    settings = get_settings()
    database = get_database()
    return {
        "status": "ok",
        "version": app.version,
        "database": database.path,
        "integrations": settings.runtime_status(),
        "tracks": {code: track.label for code, track in TRACKS.items()},
        "statuses": list(STATUSES),
    }


@app.get("/", include_in_schema=False)
def index() -> RedirectResponse:
    return RedirectResponse(url="/apply")


@app.get("/apply", response_class=HTMLResponse, include_in_schema=False)
def apply_form() -> HTMLResponse:
    html = (STATIC_DIR / "apply.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html)


@app.get("/apply/success", response_class=HTMLResponse, include_in_schema=False)
def apply_success(application_id: str = Query(default="")) -> HTMLResponse:
    html = (STATIC_DIR / "success.html").read_text(encoding="utf-8")
    safe_id = "".join(char for char in application_id if char.isalnum() or char == "-")
    return HTMLResponse(content=html.replace("{{APPLICATION_ID}}", safe_id or "unknown"))


def _throttle(client: str) -> None:
    now = time.monotonic()
    window = _submission_log[client]
    while window and now - window[0] > SUBMISSION_WINDOW_SECONDS:
        window.popleft()
    if len(window) >= SUBMISSION_LIMIT:
        raise HTTPException(status_code=429, detail="too many submissions from this address")
    window.append(now)


@app.post("/apply", include_in_schema=False)
def apply_form_submit(
    request: Request,
    ctx: ServiceContext = Depends(get_ctx),
    full_name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    track: str = Form(...),
    university: str = Form(...),
    major: str = Form(...),
    graduation_year: int = Form(...),
    city: str = Form(...),
    technical_background: str = Form(...),
    project_experience: str = Form(...),
    motivation: str = Form(...),
    weekly_hours: int = Form(...),
    linkedin_url: str | None = Form(default=None),
    portfolio_url: str | None = Form(default=None),
    heard_about: str | None = Form(default=None),
    consent: bool = Form(default=False),
) -> RedirectResponse:
    _throttle(request.client.host if request.client else "unknown")
    payload = ApplicationCreate(
        full_name=full_name,
        email=email,
        phone=phone,
        track=track,
        university=university,
        major=major,
        graduation_year=graduation_year,
        city=city,
        technical_background=technical_background,
        project_experience=project_experience,
        motivation=motivation,
        weekly_hours=weekly_hours,
        linkedin_url=linkedin_url,
        portfolio_url=portfolio_url,
        heard_about=heard_about,
        consent=consent,
    )
    result = submit_application(ctx, payload)
    return RedirectResponse(
        url=f"/apply/success?application_id={result['application_id']}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@app.post("/api/applications", status_code=201)
def create_application(
    payload: ApplicationCreate,
    request: Request,
    ctx: ServiceContext = Depends(get_ctx),
) -> dict[str, Any]:
    _throttle(request.client.host if request.client else "unknown")
    return submit_application(ctx, payload)


@app.get("/api/applications")
def read_applications(
    ctx: ServiceContext = Depends(get_ctx),
    status_filter: str | None = Query(default=None, alias="status"),
    track: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    if status_filter and status_filter not in STATUSES:
        raise HTTPException(status_code=422, detail=f"unknown status {status_filter}")
    if track and track not in TRACKS:
        raise HTTPException(status_code=422, detail=f"unknown track {track}")
    records = list_applications(ctx, status=status_filter, track=track, limit=limit)
    return {"count": len(records), "applications": records}


@app.get("/api/applications/{application_id}")
def read_application(
    application_id: str,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    record = get_application(ctx, application_id)
    return {
        "application": record,
        "analysis": get_analysis(ctx, application_id),
        "status_history": status_history(ctx, application_id),
    }


@app.post("/api/applications/{application_id}/analyse")
def analyse(
    application_id: str,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return analyse_application(ctx, application_id)


@app.post("/api/applications/{application_id}/route")
def route(
    application_id: str,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return route_application(ctx, application_id)


@app.post("/api/applications/{application_id}/status")
def update_status(
    application_id: str,
    payload: StatusChangeRequest,
    ctx: ServiceContext = Depends(get_ctx),
    role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return change_status(ctx, application_id, payload, actor_role=role)


@app.get("/api/queues")
def read_queues(
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    summary = queue_summary(ctx)
    if {item["queue"] for item in summary} != set(QUEUES):
        raise HTTPException(status_code=500, detail="queue configuration mismatch")
    return {"count": len(summary), "queues": summary}


@app.get("/api/students")
def read_students(
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    students = student_overview(ctx)
    return {"count": len(students), "students": students}


@app.get("/api/students/{student_id}")
def read_student(
    student_id: str,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return student_progress(ctx, student_id)


@app.post("/api/students", status_code=201)
def enrol(
    payload: StudentEnrolment,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("admin")),
) -> dict[str, Any]:
    return enrol_student(ctx, payload.application_id, payload.cohort)


@app.post("/api/attendance", status_code=201)
def attendance(
    payload: AttendanceCreate,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return record_attendance(ctx, payload)


@app.post("/api/assignments", status_code=201)
def assignments(
    payload: AssignmentCreate,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return create_assignment(ctx, payload)


@app.post("/api/assignments/submit")
def submit_assignment(
    payload: AssignmentSubmission,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return record_submission(ctx, payload)


@app.get("/api/metrics")
def metrics(
    ctx: ServiceContext = Depends(get_ctx),
    week_start: date | None = Query(default=None),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return compute_weekly_metrics(ctx, week_start)


@app.post("/api/reports/weekly", status_code=201)
def create_report(
    payload: ReportRequest | None = None,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("admin")),
) -> dict[str, Any]:
    request_body = payload or ReportRequest()
    return generate_weekly_report(
        ctx, week_start=request_body.week_start, email_to=request_body.email_to
    )


@app.get("/api/reports")
def read_reports(
    ctx: ServiceContext = Depends(get_ctx),
    limit: int = Query(default=20, ge=1, le=100),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    reports = list_reports(ctx, limit)
    return {"count": len(reports), "reports": reports}


@app.get("/api/reports/{report_code}")
def read_report(
    report_code: str,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    return get_report(ctx, report_code)


@app.get("/api/runs")
def read_runs(
    ctx: ServiceContext = Depends(get_ctx),
    limit: int = Query(default=25, ge=1, le=200),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    runs = recent_runs(ctx, limit)
    failed = sum(1 for run in runs if run["state"] == "failed")
    return {"count": len(runs), "failed": failed, "runs": runs}


@app.post("/api/jobs/{job_name}")
def run_job(
    job_name: str,
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("admin")),
) -> dict[str, Any]:
    jobs = {
        "deadline-reminders": run_deadline_reminders,
        "overdue-notices": run_overdue_notices,
        "inactivity-detection": run_inactivity_detection,
    }
    job = jobs.get(job_name)
    if job is None:
        raise HTTPException(
            status_code=404, detail=f"unknown job {job_name}; available: {', '.join(sorted(jobs))}"
        )
    return job(ctx)


@app.get("/api/summary")
def summary(
    ctx: ServiceContext = Depends(get_ctx),
    _role: str = Depends(require_role("reviewer", "admin")),
) -> dict[str, Any]:
    settings = get_settings()
    counts = {status: 0 for status in STATUSES}
    for row in ctx.db.query("SELECT status, COUNT(*) AS total FROM applications GROUP BY status"):
        counts[row["status"]] = row["total"]
    reports = list_reports(ctx, 1)
    return {
        "applications_by_status": counts,
        "applications_total": sum(counts.values()),
        "queues": queue_summary(ctx),
        "students": len(student_overview(ctx)),
        "emails_logged": int(ctx.db.scalar("SELECT COUNT(*) FROM emails") or 0),
        "emails_failed": int(
            ctx.db.scalar("SELECT COUNT(*) FROM emails WHERE state = 'failed'") or 0
        ),
        "workflow_failures": int(
            ctx.db.scalar("SELECT COUNT(*) FROM workflow_runs WHERE state = 'failed'") or 0
        ),
        "latest_report": reports[0] if reports else None,
        "integrations": settings.runtime_status(),
        "repo_root": str(REPO_ROOT),
    }
