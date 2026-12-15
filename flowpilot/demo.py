"""End-to-end demo: the full GTC scenario in one command.

Run ``python -m flowpilot.demo`` (or ``./demo.sh``) to execute:

1. seed twelve applicants across the three tracks
2. submit one new application through the intake service
3. show duplicate protection rejecting a resubmission
4. analyse the new application with the offline provider
5. route it to the AI Automation review queue
6. record a human review decision and send the personalised shortlist email
7. show the code refusing an automated status change and an unapproved offer email
8. complete the journey to acceptance, enrol the student and record activity
9. run the monitoring jobs and the weekly management report
10. print the state the dashboard reads
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from typing import Any

from .adapters.base import EmailMessage
from .config import get_settings
from .domain import STATUSES, TRACKS
from .models import (
    ApplicationCreate,
    AssignmentCreate,
    AssignmentSubmission,
    AttendanceCreate,
    StatusChangeRequest,
)
from .seed import COHORT, REVIEWER, seed
from .services.analysis import analyse_application, get_analysis
from .services.applications import submit_application
from .services.audit import recent_runs
from .services.communication import send_email
from .services.context import build_context
from .services.errors import DuplicateApplication, InvalidTransition, NotAuthorised
from .services.monitoring import (
    create_assignment,
    enrol_student,
    record_attendance,
    record_submission,
    run_deadline_reminders,
    run_inactivity_detection,
    run_overdue_notices,
    student_overview,
)
from .services.reporting import generate_weekly_report, list_reports
from .services.routing import queue_summary, route_application
from .services.status import change_status
from .timeutil import local_today

DEMO_APPLICANT = {
    "full_name": "Hana Magdy",
    "email": "hana.magdy@example.com",
    "phone": "+20 128 446 7711",
    "track": "ai_automation",
    "university": "Minia University",
    "major": "Computer Science",
    "graduation_year": 2027,
    "city": "Minia",
    "linkedin_url": "https://www.linkedin.com/in/hana-magdy-example",
    "portfolio_url": "https://github.com/hana-example",
    "technical_background": (
        "I use Python every day for coursework and automation scripts. I built a form-to-sheet "
        "automation with n8n and the Google Sheets API, and I write SQL against PostgreSQL for "
        "my data analysis course. I have also used the OpenAI API for a summarisation tool."
    ),
    "project_experience": (
        "I built an application intake automation that validates form answers, writes them to a "
        "sheet and emails a confirmation. It removed about 4 hours of manual copying every week "
        "and I documented the failure cases in the README."
    ),
    "motivation": (
        "I want to run the operations side of an education programme: intake, review routing and "
        "weekly reporting, with automation doing the repetitive parts and humans making decisions."
    ),
    "weekly_hours": 14,
    "heard_about": "University career fair",
}


def heading(text: str) -> None:
    print()
    print(text)
    print("-" * len(text))


def kv(label: str, value: Any) -> None:
    print(f"  {label:<28} {value}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the GTC FlowPilot end-to-end demo")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="rebuild the database from scratch before running (default: on unless --keep-data)",
    )
    parser.add_argument("--keep-data", action="store_true", help="keep the existing database")
    parser.add_argument("--json", action="store_true", help="print the final state as JSON")
    args = parser.parse_args(argv)

    settings = get_settings(refresh=True)
    ctx = build_context(settings=settings)
    reset = args.reset or not args.keep_data

    print("GTC FlowPilot demo")
    print("=" * 60)
    kv("database", settings.database_path)
    kv("ai provider", f"{settings.ai_provider} ({ctx.ai.model_name})")
    kv("email provider", settings.email_provider)
    kv("sheets provider", settings.sheets_provider)
    kv("timezone", settings.timezone)

    heading("Step 1  Seed the programme data")
    seeded = seed(ctx, reset=reset)
    if seeded["skipped"]:
        print(f"  {seeded['reason']}")
    else:
        kv("applications created", seeded["applications"])
        kv("human decisions", seeded["decisions"])
        kv("students enrolled", len(seeded["students"]))
        kv("reminders sent", seeded["jobs"]["deadline_reminders"]["sent"])
        kv("overdue notices sent", seeded["jobs"]["overdue_notices"]["sent"])
        kv("inactive students flagged", len(seeded["jobs"]["inactivity_detection"]["flagged"]))

    heading("Step 2  Submit a new application")
    submission = submit_application(ctx, ApplicationCreate(**DEMO_APPLICANT))
    application_id = submission["application_id"]
    kv("application id", application_id)
    kv("status", submission["status"])
    kv("review queue", submission["review_queue"])
    kv("confirmation email", submission["confirmation_email"])

    heading("Step 3  Duplicate submission protection")
    try:
        submit_application(ctx, ApplicationCreate(**DEMO_APPLICANT))
        print("  ERROR: duplicate submission was accepted")
        return 1
    except DuplicateApplication as exc:
        print(f"  rejected as expected -> existing application {exc.existing_application_id}")

    heading("Step 4  AI analysis of the application")
    analysis = analyse_application(ctx, application_id)
    result = analysis["analysis"]
    kv("provider", f"{analysis['provider']} ({analysis['model']})")
    kv("track relevance", result["track_relevance"])
    kv("recommendation", result["review_recommendation"])
    kv("technical skills", ", ".join(result["technical_skills"]))
    kv("strengths", len(result["strengths"]))
    for strength in result["strengths"][:2]:
        print(f"    - {strength}")
    kv("skill gaps", len(result["skill_gaps"]))
    for gap in result["skill_gaps"][:2]:
        print(f"    - {gap}")
    print("  suggested interview questions:")
    for question in result["suggested_interview_questions"][:3]:
        print(f"    - {question}")

    heading("Step 5  Route to the review queue")
    routed = route_application(ctx, application_id)
    kv("queue", routed["review_queue"])
    kv("track", routed["track_label"])
    for queue in queue_summary(ctx):
        print(
            f"    {queue['track_label']:<18} total {queue['total']:>3}   "
            f"awaiting review {queue['awaiting_review']:>3}"
        )

    heading("Step 6  Human review decision and personalised email")
    first = change_status(
        ctx,
        application_id,
        StatusChangeRequest(
            to_status="under_review",
            actor=REVIEWER,
            note="Application read in full, moving to the review queue.",
        ),
        actor_role="reviewer",
    )
    kv("status", f"{first['previous_status']} -> {first['status']}")
    kv("email", f"{first['email_template']} ({first['email_state']})")

    second = change_status(
        ctx,
        application_id,
        StatusChangeRequest(
            to_status="shortlisted",
            actor=REVIEWER,
            note="Strong automation project and clear written answers.",
        ),
        actor_role="reviewer",
    )
    kv("status", f"{second['previous_status']} -> {second['status']}")
    kv("email", f"{second['email_template']} ({second['email_state']})")
    email_row = ctx.db.query_one(
        "SELECT subject, body FROM emails WHERE application_id = ? AND template_key = ? "
        "ORDER BY id DESC LIMIT 1",
        (application_id, "status_shortlisted"),
    )
    if email_row is not None:
        print("  email that was sent:")
        print(f"    subject: {email_row['subject']}")
        for line in email_row["body"].splitlines()[:4]:
            print(f"    {line}")

    heading("Step 7  Rules the code enforces")
    try:
        change_status(
            ctx,
            application_id,
            StatusChangeRequest(
                to_status="accepted", actor="flowpilot-worker", note="Automated acceptance attempt"
            ),
            actor_role="system",
        )
        print("  ERROR: a non-human role changed the status")
        return 1
    except NotAuthorised as exc:
        print(f"  automated status change refused -> {exc}")

    try:
        change_status(
            ctx,
            application_id,
            StatusChangeRequest(
                to_status="accepted", actor=REVIEWER, note="Skipping the interview step"
            ),
            actor_role="reviewer",
        )
        print("  ERROR: an invalid transition was allowed")
        return 1
    except InvalidTransition as exc:
        print(f"  invalid transition refused -> {exc}")

    try:
        send_email(
            ctx,
            EmailMessage(
                to=DEMO_APPLICANT["email"],
                subject="Welcome to the GTC internship",
                body="An automated step tried to send an offer.",
                template_key="status_accepted",
                application_id=application_id,
            ),
        )
        print("  ERROR: an offer email was sent without a human status change")
        return 1
    except NotAuthorised as exc:
        print(f"  offer email without a status change refused -> {exc}")

    heading("Step 8  Finish the journey and enrol the student")
    for target, note in (
        ("interview_scheduled", "Interview booked for Thursday."),
        ("accepted", "Panel agreed after the interview."),
    ):
        step = change_status(
            ctx,
            application_id,
            StatusChangeRequest(to_status=target, actor=REVIEWER, note=note),
            actor_role="reviewer",
        )
        kv("status", f"{step['previous_status']} -> {step['status']}")
        kv("email", f"{step['email_template']} ({step['email_state']})")

    enrolment = enrol_student(ctx, application_id, COHORT)
    student_id = enrolment["student_id"]
    kv("student id", student_id)
    today = local_today()
    record_attendance(
        ctx,
        AttendanceCreate(
            student_id=student_id,
            session_date=today.isoformat(),
            session_topic="Automation review clinic",
            state="present",
        ),
    )
    create_assignment(
        ctx,
        AssignmentCreate(
            student_id=student_id,
            assignment_code="W5-AUTOMATION",
            title="Build a form-to-sheet automation",
            due_date=(today + timedelta(days=2)).isoformat(),
        ),
    )
    record_submission(
        ctx,
        AssignmentSubmission(
            student_id=student_id,
            assignment_code="W5-AUTOMATION",
            submitted_at=today.isoformat(),
            grade=91.0,
        ),
    )
    progress = next(
        item for item in student_overview(ctx) if item["student_id"] == student_id
    )
    kv("progress", f"{progress['progress_percent']} percent")
    kv("attendance", f"{progress['attendance_present']}/{progress['attendance_total']}")
    kv("assignments submitted", f"{progress['assignments_submitted']}/{progress['assignments_total']}")

    heading("Step 9  Monitoring jobs")
    jobs = {
        "deadline_reminders": run_deadline_reminders(ctx),
        "overdue_notices": run_overdue_notices(ctx),
        "inactivity_detection": run_inactivity_detection(ctx),
    }
    for name, outcome in jobs.items():
        summary = ", ".join(
            f"{key}={value}" for key, value in outcome.items() if key not in {"job", "flagged"}
        )
        if outcome.get("flagged"):
            summary = f"{summary}, flagged={', '.join(outcome['flagged'])}"
        kv(name, summary)

    heading("Step 10  Weekly management report")
    report = generate_weekly_report(ctx)
    metrics = report["metrics"]
    kv("report code", report["report_code"])
    kv("week", f"{report['week_start']} to {report['week_end']}")
    kv("applications", f"{metrics['applications_total']} total, {metrics['applications_new_this_week']} new")
    kv("by track", metrics["applications_by_track"])
    kv("review backlog", metrics["review_backlog"])
    kv("shortlist rate", f"{metrics['shortlist_rate']:.0%}")
    kv("acceptance rate", f"{metrics['acceptance_rate']:.0%}")
    kv("attendance rate", f"{metrics['attendance_rate']:.0%}")
    kv("submission rate", f"{metrics['assignment_submission_rate']:.0%}")
    kv("students inactive", metrics["students_inactive"])
    kv("email", f"{report['email_state']} to {report['emailed_to']}")
    print("  narrative:")
    print(f"    {report['summary']}")

    heading("State the dashboard reads")
    counts = {status: 0 for status in STATUSES}
    for row in ctx.db.query("SELECT status, COUNT(*) AS total FROM applications GROUP BY status"):
        counts[row["status"]] = row["total"]
    kv("applications by status", counts)
    kv("students", len(student_overview(ctx)))
    kv("reports stored", len(list_reports(ctx)))
    runs = recent_runs(ctx, limit=200)
    failed = sum(1 for run in runs if run["state"] == "failed")
    kv("workflow runs", f"{len(runs)} recorded, {failed} failed")
    kv("emails logged", ctx.db.scalar("SELECT COUNT(*) FROM emails"))
    kv("api", settings.api_base_url)
    kv("dashboard", "streamlit run flowpilot/dashboard/app.py")

    print()
    print("Demo complete. Start the API with ./run_api.sh and the dashboard with ./run_dashboard.sh")

    if args.json:
        print()
        print(json.dumps({"application_id": application_id, "student_id": student_id,
                          "report_code": report["report_code"], "metrics": metrics}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
