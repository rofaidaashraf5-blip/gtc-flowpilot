"""GTC FlowPilot dashboard.

Five sections, one palette (navy, white, cyan), and every number comes from the
FastAPI service over HTTP. The dashboard holds no database access of its own.

Run with: streamlit run flowpilot/dashboard/app.py
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

import httpx
import pandas as pd
import streamlit as st

API_BASE = os.environ.get("FLOWPILOT_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
REVIEWER_KEY = os.environ.get("FLOWPILOT_REVIEWER_KEY", "reviewer-local-key")
ADMIN_KEY = os.environ.get("FLOWPILOT_ADMIN_KEY", "admin-local-key")

NAVY = "#0b1f3a"
NAVY_SOFT = "#12294a"
CYAN = "#00c2d1"
WHITE = "#ffffff"
MUTED = "#c3d2e4"

STATUSES = [
    "submitted",
    "under_review",
    "shortlisted",
    "interview_scheduled",
    "accepted",
    "rejected",
]
TRANSITIONS = {
    "submitted": ["under_review", "rejected"],
    "under_review": ["shortlisted", "rejected"],
    "shortlisted": ["interview_scheduled", "rejected"],
    "interview_scheduled": ["accepted", "rejected"],
    "accepted": [],
    "rejected": [],
}
SECTIONS = [
    "Pipeline Overview",
    "Review Queues",
    "Student Monitoring",
    "Weekly Reports",
    "System Health",
]

st.set_page_config(
    page_title="GTC FlowPilot",
    page_icon=None,
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(
    f"""
    <style>
      .stApp {{ background: {NAVY}; color: {WHITE}; }}
      section[data-testid="stSidebar"] {{ background: {NAVY_SOFT}; }}
      h1, h2, h3, h4, p, span, label, div {{ color: {WHITE}; }}
      .fp-kpi {{
        background: {NAVY_SOFT};
        border: 1px solid rgba(0, 194, 209, 0.28);
        border-top: 3px solid {CYAN};
        border-radius: 8px;
        padding: 14px 16px;
        margin-bottom: 8px;
      }}
      .fp-kpi .label {{ color: {MUTED}; font-size: 12px; letter-spacing: 1px; text-transform: uppercase; }}
      .fp-kpi .value {{ color: {WHITE}; font-size: 26px; font-weight: 700; }}
      .fp-kpi .note {{ color: {CYAN}; font-size: 12px; }}
      .fp-panel {{
        background: {NAVY_SOFT};
        border: 1px solid rgba(195, 210, 228, 0.18);
        border-radius: 8px;
        padding: 16px 18px;
        margin-bottom: 12px;
      }}
      .fp-tag {{
        display: inline-block; padding: 2px 10px; border-radius: 10px;
        background: rgba(0, 194, 209, 0.16); color: {CYAN}; font-size: 12px;
        margin-right: 6px;
      }}
      div[data-testid="stDataFrame"] {{ background: {NAVY_SOFT}; }}
      .stButton button {{
        background: {CYAN}; color: {NAVY}; font-weight: 700; border: 0; border-radius: 6px;
      }}
      .stTabs [data-baseweb="tab"] {{ color: {MUTED}; }}
      .stTabs [aria-selected="true"] {{ color: {CYAN}; }}
    </style>
    """,
    unsafe_allow_html=True,
)


class ApiError(RuntimeError):
    pass


def api_get(path: str, params: dict[str, Any] | None = None, *, admin: bool = False) -> Any:
    key = ADMIN_KEY if admin else REVIEWER_KEY
    try:
        response = httpx.get(
            f"{API_BASE}{path}", params=params, headers={"X-API-Key": key}, timeout=30.0
        )
    except httpx.HTTPError as exc:
        raise ApiError(f"API unreachable at {API_BASE}: {exc}") from exc
    if response.status_code >= 400:
        raise ApiError(f"{response.status_code}: {response.text[:300]}")
    return response.json()


def api_post(
    path: str, body: dict[str, Any] | None = None, *, admin: bool = False
) -> Any:
    key = ADMIN_KEY if admin else REVIEWER_KEY
    try:
        response = httpx.post(
            f"{API_BASE}{path}", json=body or {}, headers={"X-API-Key": key}, timeout=60.0
        )
    except httpx.HTTPError as exc:
        raise ApiError(f"API unreachable at {API_BASE}: {exc}") from exc
    if response.status_code >= 400:
        raise ApiError(f"{response.status_code}: {response.text[:300]}")
    return response.json()


def kpi(label: str, value: Any, note: str = "") -> str:
    return (
        f'<div class="fp-kpi"><div class="label">{label}</div>'
        f'<div class="value">{value}</div>'
        f'<div class="note">{note}</div></div>'
    )


def panel(title: str, body_html: str) -> None:
    st.markdown(
        f'<div class="fp-panel"><h4 style="margin:0 0 8px">{title}</h4>{body_html}</div>',
        unsafe_allow_html=True,
    )


def percent(value: float) -> str:
    return f"{value * 100:.0f}%"


def render_pipeline() -> None:
    summary = api_get("/api/summary")
    metrics = api_get("/api/metrics")

    st.markdown("### Pipeline overview")
    st.caption(
        f"Week of {metrics['week_start']} to {metrics['week_end']} · every figure is read from the API"
    )

    row1 = st.columns(4)
    row1[0].markdown(kpi("Applications", summary["applications_total"], "all time"), unsafe_allow_html=True)
    row1[1].markdown(
        kpi("New this week", metrics["applications_new_this_week"], "intake"), unsafe_allow_html=True
    )
    row1[2].markdown(
        kpi("Review backlog", metrics["review_backlog"], "submitted or in review"),
        unsafe_allow_html=True,
    )
    row1[3].markdown(
        kpi("Shortlist rate", percent(metrics["shortlist_rate"]), "human decisions"),
        unsafe_allow_html=True,
    )

    row2 = st.columns(4)
    row2[0].markdown(
        kpi("Acceptance rate", percent(metrics["acceptance_rate"]), "human decisions"),
        unsafe_allow_html=True,
    )
    row2[1].markdown(
        kpi("Active students", metrics["students_active"], "enrolled"), unsafe_allow_html=True
    )
    row2[2].markdown(
        kpi("Inactive students", metrics["students_inactive"], "over 7 days quiet"),
        unsafe_allow_html=True,
    )
    row2[3].markdown(
        kpi("Workflow failures", metrics["workflow_failures_this_week"], "this week"),
        unsafe_allow_html=True,
    )

    left, right = st.columns(2)
    with left:
        st.markdown("#### Applications by status")
        status_frame = pd.DataFrame(
            {
                "status": list(metrics["applications_by_status"].keys()),
                "applications": list(metrics["applications_by_status"].values()),
            }
        ).set_index("status")
        st.bar_chart(status_frame, color=CYAN, height=260)
    with right:
        st.markdown("#### Applications by track")
        track_frame = pd.DataFrame(
            {
                "track": list(metrics["applications_by_track"].keys()),
                "applications": list(metrics["applications_by_track"].values()),
            }
        ).set_index("track")
        st.bar_chart(track_frame, color=CYAN, height=260)

    left, right = st.columns(2)
    with left:
        st.markdown("#### AI recommendation mix")
        mix = metrics["ai_recommendation_mix"] or {"none": 0}
        st.dataframe(
            pd.DataFrame({"recommendation": list(mix.keys()), "applications": list(mix.values())}),
            hide_index=True,
            use_container_width=True,
        )
        st.caption("Recommendations only. Accepting or rejecting an applicant is always a human step.")
    with right:
        st.markdown("#### Most requested skills")
        skills = metrics["top_skills_detected"] or [{"skill": "none yet", "applications": 0}]
        st.dataframe(pd.DataFrame(skills), hide_index=True, use_container_width=True)

    st.markdown("#### Queue load")
    queues = pd.DataFrame(
        [
            {
                "track": queue["track_label"],
                "total": queue["total"],
                "awaiting review": queue["awaiting_review"],
                "shortlisted": queue["counts_by_status"]["shortlisted"],
                "accepted": queue["counts_by_status"]["accepted"],
            }
            for queue in summary["queues"]
        ]
    )
    st.dataframe(queues, hide_index=True, use_container_width=True)


def render_review_queues() -> None:
    st.markdown("### Review queues")
    st.caption("A reviewer reads the application, the analysis, and then records the decision.")
    summary = api_get("/api/summary")
    tabs = st.tabs([queue["track_label"] for queue in summary["queues"]])
    for tab, queue in zip(tabs, summary["queues"]):
        with tab:
            applications = api_get(
                "/api/applications", {"track": queue["track"], "limit": 200}
            )["applications"]
            if not applications:
                st.info("No applications in this queue yet.")
                continue
            table = pd.DataFrame(
                [
                    {
                        "application": item["application_id"],
                        "name": item["full_name"],
                        "status": item["status"],
                        "analysis": item["analysis_status"],
                        "recommendation": item["ai_recommendation"] or "-",
                        "received": item["created_at"][:10],
                    }
                    for item in applications
                ]
            )
            st.dataframe(table, hide_index=True, use_container_width=True)

            options = {f"{item['application_id']} · {item['full_name']}": item["application_id"] for item in applications}
            open_statuses = ["submitted", "under_review", "shortlisted", "interview_scheduled"]
            default_index = next(
                (
                    position
                    for position, item in enumerate(applications)
                    if item["status"] in open_statuses
                ),
                0,
            )
            choice = st.selectbox(
                "Open an application",
                list(options),
                index=default_index,
                key=f"select-{queue['track']}",
            )
            application_id = options[choice]
            detail = api_get(f"/api/applications/{application_id}")
            record = detail["application"]
            analysis = detail["analysis"]

            left, right = st.columns([3, 2])
            with left:
                panel(
                    f"{record['full_name']} · {record['application_id']}",
                    f"""
                    <p><span class="fp-tag">{record['track']}</span>
                    <span class="fp-tag">{record['status']}</span>
                    <span class="fp-tag">{record['analysis_status']}</span></p>
                    <p><strong>Study</strong> {record['university']} · {record['major']} · class of {record['graduation_year']}</p>
                    <p><strong>Availability</strong> {record['weekly_hours']} hours per week · <strong>City</strong> {record['city']}</p>
                    <p><strong>Background</strong><br>{record['technical_background']}</p>
                    <p><strong>Projects</strong><br>{record['project_experience']}</p>
                    <p><strong>Motivation</strong><br>{record['motivation']}</p>
                    """,
                )
                if analysis:
                    skills = ", ".join(analysis["technical_skills"]) or "none detected"
                    gaps = "".join(f"<li>{gap}</li>" for gap in analysis["skill_gaps"]) or "<li>No gaps flagged</li>"
                    questions = "".join(
                        f"<li>{question}</li>" for question in analysis["suggested_interview_questions"]
                    )
                    strengths = "".join(f"<li>{item}</li>" for item in analysis["strengths"])
                    panel(
                        f"AI analysis · relevance {analysis['track_relevance']:.2f} · {analysis['review_recommendation']}",
                        f"""
                        <p>{analysis['applicant_summary']}</p>
                        <p><strong>Skills</strong> {skills}</p>
                        <p><strong>Strengths</strong></p><ul>{strengths}</ul>
                        <p><strong>Gaps</strong></p><ul>{gaps}</ul>
                        <p><strong>Interview questions</strong></p><ul>{questions}</ul>
                        <p class="fp-tag">provider {analysis['provider']} · {analysis['model']}</p>
                        """,
                    )
                else:
                    st.info("No analysis stored yet. Run the analysis from the API.")
            with right:
                st.markdown("#### Record a human decision")
                allowed = TRANSITIONS.get(record["status"], [])
                if not allowed:
                    st.caption(f"{record['status']} is a final state.")
                else:
                    with st.form(key=f"status-{application_id}"):
                        target = st.selectbox("New status", allowed)
                        actor = st.text_input("Reviewer name", value="Layla Hassan")
                        note = st.text_area("Review note", value="Reviewed against track requirements.")
                        submitted = st.form_submit_button("Apply status change")
                    if submitted:
                        try:
                            result = api_post(
                                f"/api/applications/{application_id}/status",
                                {"to_status": target, "actor": actor, "note": note},
                            )
                            st.success(
                                f"{result['previous_status']} -> {result['status']} · "
                                f"email {result['email_state']} ({result['email_template'] or 'none'})"
                            )
                            st.rerun()
                        except ApiError as exc:
                            st.error(str(exc))
                st.markdown("#### Status history")
                history = detail["status_history"]
                if history:
                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "when": item["created_at"][:16].replace("T", " "),
                                    "from": item["from_status"],
                                    "to": item["to_status"],
                                    "by": f"{item['actor']} ({item['actor_role']})",
                                }
                                for item in history
                            ]
                        ),
                        hide_index=True,
                        use_container_width=True,
                    )
                else:
                    st.caption("No status changes recorded yet.")


def render_monitoring() -> None:
    st.markdown("### Student monitoring")
    students = api_get("/api/students")["students"]
    if not students:
        st.info("No students enrolled yet.")
        return

    frame = pd.DataFrame(
        [
            {
                "student": item["student_id"],
                "name": item["full_name"],
                "track": item["track_label"],
                "progress %": item["progress_percent"],
                "attendance": f"{item['attendance_present']}/{item['attendance_total']}",
                "submitted": f"{item['assignments_submitted']}/{item['assignments_total']}",
                "overdue": item["assignments_overdue"],
                "days quiet": item["days_since_activity"],
                "state": "inactive" if item["inactive"] else "active",
            }
            for item in students
        ]
    )
    inactive = [item for item in students if item["inactive"]]

    row = st.columns(4)
    row[0].markdown(kpi("Students", len(students), "enrolled"), unsafe_allow_html=True)
    row[1].markdown(
        kpi(
            "Average progress",
            f"{sum(item['progress_percent'] for item in students) / len(students):.1f}%",
            "all students",
        ),
        unsafe_allow_html=True,
    )
    row[2].markdown(kpi("Inactive", len(inactive), "over 7 days"), unsafe_allow_html=True)
    row[3].markdown(
        kpi(
            "Overdue assignments",
            sum(item["assignments_overdue"] for item in students),
            "not submitted",
        ),
        unsafe_allow_html=True,
    )

    st.dataframe(frame, hide_index=True, use_container_width=True)

    choice = st.selectbox("Open a student", [item["student_id"] for item in students])
    detail = api_get(f"/api/students/{choice}")
    left, right = st.columns([2, 3])
    with left:
        panel(
            f"{detail['full_name']} · {detail['student_id']}",
            f"""
            <p><span class="fp-tag">{detail['track_label']}</span>
            <span class="fp-tag">{detail['cohort']}</span></p>
            <p><strong>Progress</strong> {detail['progress_percent']}%</p>
            <p><strong>Attendance</strong> {detail['attendance_present']}/{detail['attendance_total']}
            ({percent(detail['attendance_rate'])})</p>
            <p><strong>Assignments</strong> {detail['assignments_submitted']}/{detail['assignments_total']}
            ({percent(detail['submission_rate'])})</p>
            <p><strong>Average grade</strong> {detail['average_grade'] if detail['average_grade'] is not None else 'not graded'}</p>
            <p><strong>Last activity</strong> {detail['last_activity']} ({detail['days_since_activity']} days ago)</p>
            """,
        )
        if st.button("Run inactivity detection", key="run-inactivity"):
            try:
                result = api_post("/api/jobs/inactivity-detection", admin=True)
                st.success(
                    f"flagged {len(result['flagged'])}, emails sent {result['sent']}, "
                    f"skipped {result['skipped']}"
                )
            except ApiError as exc:
                st.error(str(exc))
    with right:
        st.markdown("#### Assignments")
        st.dataframe(
            pd.DataFrame(detail["assignments"]),
            hide_index=True,
            use_container_width=True,
        )
    if inactive:
        st.markdown("#### Inactive students")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "student": item["student_id"],
                        "name": item["full_name"],
                        "days quiet": item["days_since_activity"],
                        "last activity": item["last_activity"],
                    }
                    for item in inactive
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )


def render_reports() -> None:
    st.markdown("### Weekly management reports")
    metrics = api_get("/api/metrics")
    reports = api_get("/api/reports")["reports"]

    st.markdown("#### This week")
    row = st.columns(4)
    row[0].markdown(kpi("Applications", metrics["applications_total"], "on record"), unsafe_allow_html=True)
    row[1].markdown(
        kpi("Attendance", percent(metrics["attendance_rate"]), "present rate"), unsafe_allow_html=True
    )
    row[2].markdown(
        kpi("Submission", percent(metrics["assignment_submission_rate"]), "assignments in"),
        unsafe_allow_html=True,
    )
    row[3].markdown(
        kpi("Average progress", f"{metrics['average_progress_percent']:.1f}%", "students"),
        unsafe_allow_html=True,
    )

    left, right = st.columns([3, 2])
    with left:
        metric_frame = pd.DataFrame(
            [
                {"metric": key, "value": str(value)}
                for key, value in metrics.items()
                if not isinstance(value, (dict, list))
            ]
        )
        st.dataframe(metric_frame, hide_index=True, use_container_width=True)
    with right:
        st.markdown("#### Generate the report")
        st.caption("Computes the metrics, writes the narrative, stores it and emails management.")
        if st.button("Generate and email weekly report"):
            try:
                report = api_post("/api/reports/weekly", {}, admin=True)
                st.success(f"{report['report_code']} stored · email {report['email_state']}")
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))

    if not reports:
        st.info("No weekly report stored yet.")
        return

    st.markdown("#### Stored reports")
    choice = st.selectbox(
        "Report", [report["report_code"] for report in reports], format_func=lambda code: code
    )
    report = next(item for item in reports if item["report_code"] == choice)
    panel(
        f"{report['report_code']} · {report['week_start']} to {report['week_end']}",
        f"""
        <p>{report['summary']}</p>
        <p class="fp-tag">provider {report['provider']}</p>
        <p class="fp-tag">email {report['email_state'] or 'not sent'}</p>
        <p class="fp-tag">to {report['emailed_to'] or 'n/a'}</p>
        """,
    )
    flat = {
        key: value
        for key, value in report["metrics"].items()
        if not isinstance(value, (dict, list))
    }
    st.dataframe(
        pd.DataFrame([{"metric": key, "value": str(value)} for key, value in flat.items()]),
        hide_index=True,
        use_container_width=True,
    )


def render_system_health() -> None:
    st.markdown("### System health")
    summary = api_get("/api/summary")
    runs = api_get("/api/runs", {"limit": 50})
    integrations = summary["integrations"]

    row = st.columns(4)
    row[0].markdown(kpi("Emails logged", summary["emails_logged"], "all time"), unsafe_allow_html=True)
    row[1].markdown(kpi("Email failures", summary["emails_failed"], "all time"), unsafe_allow_html=True)
    row[2].markdown(
        kpi("Workflow failures", summary["workflow_failures"], "all time"), unsafe_allow_html=True
    )
    row[3].markdown(kpi("Runs shown", runs["count"], "most recent"), unsafe_allow_html=True)

    st.markdown("#### Integrations in this environment")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "integration": key,
                    "value": str(value),
                }
                for key, value in integrations.items()
            ]
        ),
        hide_index=True,
        use_container_width=True,
    )
    st.caption(
        "Mock adapters are the default so the demo runs offline. The Google Sheets, Gmail and "
        "OpenAI implementations ship with the repository but were not executed in this environment."
    )

    st.markdown("#### Workflow run log")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "when": run["started_at"][:19].replace("T", " "),
                    "workflow": run["workflow"],
                    "state": run["state"],
                    "items": run["items_processed"],
                    "error": (run["error"] or "")[:80],
                }
                for run in runs["runs"]
            ]
        ),
        hide_index=True,
        use_container_width=True,
    )


def main() -> None:
    params = st.query_params
    requested = params.get("section", SECTIONS[0])
    index = SECTIONS.index(requested) if requested in SECTIONS else 0

    st.sidebar.markdown(
        f'<h2 style="color:{CYAN};margin-bottom:0">GTC FlowPilot</h2>'
        f'<p style="color:{MUTED};font-size:12px;margin-top:2px">Operations automation</p>',
        unsafe_allow_html=True,
    )
    section = st.sidebar.radio("Section", SECTIONS, index=index, label_visibility="collapsed")
    st.query_params["section"] = section
    st.sidebar.markdown(
        f'<p style="color:{MUTED};font-size:12px">API {API_BASE}<br/>Week starting '
        f'{(date.today() - timedelta(days=date.today().weekday())).isoformat()}</p>',
        unsafe_allow_html=True,
    )

    st.markdown(
        f'<h1 style="margin-bottom:0">GTC FlowPilot</h1>'
        f'<p style="color:{MUTED};margin-top:4px">Internship operations: intake, analysis, review, '
        f'monitoring and weekly reporting</p>',
        unsafe_allow_html=True,
    )

    try:
        if section == "Pipeline Overview":
            render_pipeline()
        elif section == "Review Queues":
            render_review_queues()
        elif section == "Student Monitoring":
            render_monitoring()
        elif section == "Weekly Reports":
            render_reports()
        else:
            render_system_health()
    except ApiError as exc:
        st.error(f"API error: {exc}")
        st.caption("Start the API with ./run_api.sh and reload this page.")


main()
