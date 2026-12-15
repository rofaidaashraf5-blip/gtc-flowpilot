# GTC FlowPilot

[![tests](https://github.com/rofaidaashraf5-blip/gtc-flowpilot/actions/workflows/tests.yml/badge.svg)](https://github.com/rofaidaashraf5-blip/gtc-flowpilot/actions/workflows/tests.yml)

Operations automation for a technology education company. FlowPilot runs the GTC student journey end to end: internship application intake, an AI first pass over the written answers, routing to three review queues, status-driven email, student progress monitoring, and an automated weekly management report.

The working store is SQLite, so the whole demo runs on one machine with no external service. Every external dependency sits behind an adapter interface with two implementations: a local mock (the default) and a real one (OpenAI, Gmail, Google Sheets). The mocks are not placeholders for missing code: the analyzer really parses the free-text answers, the email sender really writes and logs a message, and the spreadsheet mirror really holds the same schema as the Sheets adapter.

## What was actually executed, and what was not

Honesty first. This repository was built and run in an environment with no OpenAI key and no Google credentials.

| Area | Implementation | Status in this repository |
| --- | --- | --- |
| Application intake, validation, duplicate protection, IDs | `flowpilot/services/applications.py` | Implemented and run (demo, API, tests) |
| Offline AI analyzer (skill extraction, relevance, gaps, questions) | `flowpilot/adapters/ai_offline.py` | Implemented and run (demo, tests) |
| OpenAI analyzer | `flowpilot/adapters/ai_openai.py` | Implemented, never run (needs `FLOWPILOT_OPENAI_API_KEY`) |
| Routing to three review queues | `flowpilot/services/routing.py` | Implemented and run |
| Human-only status changes and status emails | `flowpilot/services/status.py`, `communication.py` | Implemented and run |
| Mock email sender (writes to `outbox/`, logs every message) | `flowpilot/adapters/email_mock.py` | Implemented and run |
| Gmail sender | `flowpilot/adapters/email_gmail.py` | Implemented, never run (needs Google credentials) |
| SQLite store | `flowpilot/db.py` | Implemented and run |
| Mock Sheets mirror (same schema, CSV export) | `flowpilot/adapters/sheets_mock.py` | Implemented and run |
| Google Sheets adapter | `flowpilot/adapters/sheets_google.py` | Implemented, never run (needs a spreadsheet ID and credentials) |
| Student monitoring jobs | `flowpilot/services/monitoring.py`, `flowpilot/jobs/scheduler.py` | Implemented and run |
| Weekly report with AI narrative | `flowpilot/services/reporting.py` | Implemented and run (offline narrative) |
| FastAPI backend | `flowpilot/api/app.py` | Implemented and run (smoke-tested with curl) |
| Streamlit dashboard, five sections | `flowpilot/dashboard/app.py` | Implemented, rendered, and inspected in a real browser (see `screenshots/`) |
| Seven n8n workflow exports | `n8n/*.json` | Written as importable workflow JSON and structurally tested; never imported into a live n8n instance here |
| pytest suite | `tests/` | Implemented and run: 70 passed |
| GitHub Actions CI | `.github/workflows/tests.yml` | Runs the suite on every push |

No claim is made that the Gmail or Google Sheets integrations work: they were never executed.

## Quick start

```bash
git clone https://github.com/rofaidaashraf5-blip/gtc-flowpilot.git
cd gtc-flowpilot
./demo.sh
```

`demo.sh` creates a virtual environment, installs `requirements.txt`, copies `.env.example` to `.env` if needed, seeds the programme, runs the whole scenario, and writes the run to `docs/demo-run-output.txt`.

Then, in two terminals:

```bash
./run_api.sh          # http://127.0.0.1:8000  (docs at /docs)
./run_dashboard.sh    # http://127.0.0.1:8501
```

The application form is at <http://127.0.0.1:8000/apply>.

Scheduled jobs: `./run_jobs.sh --once` runs them all now; `./run_jobs.sh` loops and runs the daily jobs after 08:00 and the weekly report on Monday after 09:00 (last-run state comes from the workflow log, so a restart does not double-send).

Tests: `./run_tests.sh`.

## What the demo does

`python -m flowpilot.demo` prints ten steps, in order:

1. Seeds twelve applicants across the three tracks through the real services, records the reviewer decisions, enrols four students and backdates their attendance and assignments.
2. Submits one new application and shows the generated ID (`GTC-2026-AIA-0005`) and the confirmation email.
3. Resubmits the same application and shows the duplicate being rejected with the existing ID.
4. Runs the offline analyzer and prints the summary, relevance score, skills, strengths, gaps and interview questions.
5. Routes the application to the AI Automation queue and prints the load on all three queues.
6. Records two human decisions (`submitted → under_review → shortlisted`) and prints the personalised shortlist email that went out.
7. Shows the three rules the code enforces: a non-human role cannot change a status, an invalid transition is refused, and an acceptance email cannot be sent without a human status change.
8. Completes the journey to `accepted`, enrols the student, records attendance and an assignment.
9. Runs the three monitoring jobs and prints what each one did.
10. Generates the weekly report, emails it, and prints the state the dashboard reads.

The full captured run is in `docs/demo-run-output.txt`. The step-by-step version with the expected numbers is in `docs/demo-guide.md`.

## Architecture

```mermaid
flowchart LR
    subgraph Input
        FORM[HTML application form<br/>/apply]
        API_IN[POST /api/applications]
    end

    subgraph Core[FastAPI service]
        VAL[Validation<br/>+ duplicate protection]
        IDS[ID allocation<br/>GTC-YYYY-TRK-NNNN]
        AI[AI analyzer adapter]
        ROUTE[Track routing]
        STATUS[Human status service<br/>role checked]
        MON[Monitoring services]
        REP[Weekly reporting]
        LOG[(workflow_runs)]
    end

    subgraph Adapters
        AI_OFF[Offline rules analyzer]
        AI_OPEN[OpenAI analyzer]
        MAIL_M[Mock email -> outbox]
        MAIL_G[Gmail API]
        SH_M[SQLite sheet mirror]
        SH_G[Google Sheets API]
    end

    DB[(SQLite<br/>applications, analysis,<br/>students, reports)]
    DASH[Streamlit dashboard<br/>5 sections]
    N8N[n8n workflows<br/>7 exports]
    REVIEWER[Reviewer]

    FORM --> API_IN --> VAL --> IDS --> DB
    VAL --> AI
    AI --> AI_OFF
    AI --> AI_OPEN
    AI --> DB
    DB --> ROUTE --> DB
    REVIEWER --> DASH
    DASH -->|X-API-Key| STATUS
    STATUS --> DB
    STATUS --> MAIL_M
    STATUS --> MAIL_G
    DB --> SH_M
    DB --> SH_G
    DB --> MON --> MAIL_M
    DB --> REP --> MAIL_M
    N8N -->|HTTP| Core
    VAL --> LOG
    AI --> LOG
    STATUS --> LOG
```

The service owns the rules. The n8n workflows and the dashboard are shells around it: both talk to the same HTTP API, so there is one place where validation, duplicate protection, routing and the human-only status rule are enforced.

## Functional scope

1. **Application intake.** `flowpilot/api/static/apply.html` posts the exact form fields to `POST /apply` (or JSON to `POST /api/applications`). The payload is validated with pydantic plus custom rules (email shape, phone digits, graduation year range, weekly hours, minimum answer length, consent), deduplicated on a hash of email and track, given an ID, stored, mirrored to the sheet adapter, and acknowledged by email.
2. **AI analyzer.** `flowpilot/adapters/ai_offline.py` is the default. It extracts skills from a lexicon of regular expressions, pulls experience signals (durations, placements, project verbs, quantified outcomes), scores track relevance from core-skill coverage, keywords and experience, drafts strengths, gaps and interview questions from the skills that were actually mentioned, and returns exactly `applicant_summary`, `technical_skills`, `relevant_experience`, `strengths`, `skill_gaps`, `track_relevance`, `suggested_interview_questions`, `review_recommendation`. `ai_openai.py` does the same through the OpenAI JSON-schema API and needs a key.
3. **Routing.** One queue per track (`review_queue_ai_automation`, `review_queue_data_analytics`, `review_queue_web_development`) and six statuses: `submitted`, `under_review`, `shortlisted`, `interview_scheduled`, `accepted`, `rejected`. Transitions are a fixed table; the reviewer makes them.
4. **Status-driven email.** One template per status, rendered with the applicant's first name, ID and track, sent through the email adapter and logged with the status change that caused it.
5. **Student monitoring.** Enrolment (accepted applications only), attendance, assignments, deadlines, progress, last activity, and four scheduled jobs: deadline reminders, overdue notices, inactivity detection and the weekly summary.
6. **Weekly management report.** Nineteen metrics (see `METRIC_KEYS` in `flowpilot/domain.py`), a written narrative from the AI provider, stored in `reports`, mirrored to the sheet, emailed to management, and shown in the dashboard.
7. **Dashboard.** Five sections in navy, white and cyan: Pipeline Overview, Review Queues, Student Monitoring, Weekly Reports, System Health. It reads only from the API.

## The rules enforced in code

| Rule | Where | How it is tested |
| --- | --- | --- |
| Only a human reviewer or admin can change a status | `services/status.py` | `test_non_human_role_cannot_change_status` |
| An acceptance or rejection email cannot exist without a human status change for that application and status | `services/communication.py::_assert_offer_authorised` | `test_acceptance_email_requires_a_human_status_change`, `test_acceptance_email_rejects_a_system_authored_status_change`, `test_offer_email_template_must_match_the_status_change` |
| The analyzer never changes a status and never sends an offer email | `services/analysis.py` | `test_service_stores_analysis_without_changing_status` |
| Transitions follow a fixed table | `domain.py::ALLOWED_TRANSITIONS` | `test_invalid_transition_is_refused` |
| One application per email and track | `applications.py`, unique index | `test_duplicate_submission_is_rejected_with_existing_id` |
| Only accepted applicants are enrolled | `services/monitoring.py` | `test_enrolment_requires_an_accepted_application` |
| Reminders do not repeat inside their cooldown | `services/monitoring.py` | `test_deadline_reminder_is_sent_once_per_assignment` |
| Admin-only actions need the admin key | `api/app.py::require_role` | Smoke-tested with curl (403 for a reviewer key) |

## Data model

`docs/schema.md` documents every table. In short: `applications`, `application_analysis`, `status_changes`, `review_assignments`, `students`, `attendance`, `assignments`, `student_activity`, `emails`, `reports`, `workflow_runs`, `sheets_mirror`, `counters`.

`sheets_mirror` holds the same columns as the Google Sheets schema in `flowpilot/adapters/sheets_schema.py`, so switching the sheets adapter changes the transport and nothing else. `python -c "from flowpilot.adapters.sheets_mock import MockSheetsStore; MockSheetsStore().export_csv('data/sheets')"` writes the mirror to CSV.

## API

| Method and path | Role | Purpose |
| --- | --- | --- |
| `GET /health` | public | Version, adapter modes, tracks, statuses. No applicant data. |
| `GET /apply`, `POST /apply` | public | The application form and its submission. |
| `POST /api/applications` | public | JSON intake. 201 on success, 409 on duplicate, 422 on invalid input. |
| `GET /api/applications` | reviewer | List with `status` and `track` filters. |
| `GET /api/applications/{id}` | reviewer | Application, analysis and status history. |
| `POST /api/applications/{id}/analyse` | reviewer | Run the analyzer. |
| `POST /api/applications/{id}/route` | reviewer | Place it in its queue. |
| `POST /api/applications/{id}/status` | reviewer, admin | Record a human status decision. |
| `GET /api/queues` | reviewer | Queue load by status. |
| `GET /api/students`, `GET /api/students/{id}` | reviewer | Monitoring view and progress. |
| `POST /api/students`, `/api/attendance`, `/api/assignments`, `/api/assignments/submit` | reviewer / admin | Monitoring writes. |
| `GET /api/metrics` | reviewer | Weekly metrics. |
| `POST /api/reports/weekly` | admin | Generate, store and email the weekly report. |
| `GET /api/reports`, `GET /api/reports/{code}` | reviewer | Stored reports. |
| `GET /api/runs` | reviewer | Workflow run log. |
| `POST /api/jobs/{name}` | admin | `deadline-reminders`, `overdue-notices`, `inactivity-detection`. |
| `GET /api/summary` | reviewer | The dashboard's overview payload. |

Authentication is a header: `X-API-Key: <FLOWPILOT_REVIEWER_KEY or FLOWPILOT_ADMIN_KEY>`. The key maps to a role; the role decides what the caller may do.

## n8n workflows

Seven exports in `n8n/`, each with real node types, parameters and connections, importable through the n8n UI (Workflows, Import from File):

| File | Trigger | Shape |
| --- | --- | --- |
| `01_application_submission.json` | Webhook `gtc/application` | Validate, POST to the API, notify operations on failure |
| `02_ai_analysis.json` | Every 15 minutes | List submitted applications, analyse one at a time, alert on failure |
| `03_review_routing.json` | Every 30 minutes | Route analysed applications, switch on the three queues |
| `04_status_communication.json` | Webhook `gtc/status` | Validate a reviewer decision, record it, update the sheet |
| `05_assignment_monitoring.json` | Daily 08:00 | Deadline reminders plus a summary email |
| `06_inactive_student_detection.json` | Daily 09:00 | Inactivity detection, append flags, notify |
| `07_weekly_reporting.json` | Monday 09:00 | Generate the report, email management, append the row |

The workflows call the API rather than writing to the database, so the rules stay in one place. They read `FLOWPILOT_API_BASE_URL`, `FLOWPILOT_REVIEWER_KEY`, `FLOWPILOT_ADMIN_KEY`, `FLOWPILOT_SHEETS_SPREADSHEET_ID` and `FLOWPILOT_REPORT_RECIPIENT` from the n8n environment; no secret is stored in the JSON.

## Tests and CI

```bash
./run_tests.sh
```

70 tests, all passing, covering input validation, ID generation, duplicate protection, the analyzer's JSON contract and determinism, routing, the human-only status rules, the monitoring jobs, the metrics calculation, report generation, adapter retries and failures, and the structure of the seven n8n exports.

`.github/workflows/tests.yml` runs the same suite on every push and pull request.

## Configuration

All configuration is environment variables; `.env.example` lists every one. Nothing is hardcoded, and `.env` is git-ignored. The defaults run the offline demo: `FLOWPILOT_AI_PROVIDER=offline`, `FLOWPILOT_EMAIL_PROVIDER=mock`, `FLOWPILOT_SHEETS_PROVIDER=mock`.

To use the real integrations, set the provider to `openai`, `gmail` or `google`, supply the matching credentials, and install `requirements-integrations.txt`. The real adapters fail loudly at construction if their credentials are missing rather than silently falling back to a mock.

## Privacy and security

- Applicant names, emails, phone numbers and free-text answers are stored in SQLite and shown only to role-checked callers.
- Log lines carry identifiers and counters, never applicant data; emails in logs are masked (`f***@example.com`).
- The public surface is the form, the success page and `/health`. The success page echoes only the application ID.
- Status changes and report generation are role-checked in the API and again in the service layer.
- Email templates for acceptance and rejection are guarded in `communication.py`; the guard is the only way that path can send.
- Secrets are read from the environment. The repository contains no key, token or credential.

## Known limitations

- The OpenAI, Gmail and Google Sheets adapters were written but never executed here, because no credentials existed in the build environment.
- The dashboard has no login of its own: it holds the API keys server-side and is meant to run on a trusted machine or behind a proxy.
- Email delivery is fire-and-retry with a logged failure; there is no dead-letter queue. A failed send is visible in the email log and the run log, and can be re-run.
- The offline analyzer is a rules engine. It is deterministic and explainable, but it is not a language model; the OpenAI provider is the path to richer judgement.
- Inactivity detection uses the last recorded activity, not a login event, because there is no student portal in this scope.

## Repository layout

```
flowpilot/
  adapters/      AI, email and Sheets adapters (mock + real), retry helper
  api/           FastAPI app, HTML form, success page
  dashboard/     Streamlit app, five sections
  jobs/          Scheduler for the daily and weekly jobs
  services/      Intake, analysis, routing, status, monitoring, reporting, audit
  config.py      Environment-driven settings
  db.py          SQLite schema and helpers
  domain.py      Tracks, queues, statuses, transitions, metric keys
  models.py      Pydantic contracts (application form, analysis output)
  seed.py        Simulated programme data
  demo.py        The end-to-end scenario
n8n/             Seven workflow exports
tests/           70 pytest tests
docs/            Demo guide, architecture notes, schema, captured demo run
screenshots/     The five dashboard sections, captured from a running app
```

## ملخص بالعربية

FlowPilot نظام أتمتة لشركة تعليم تقني، يدير رحلة المتدرب من التقديم حتى التقرير الأسبوعي: استقبال الطلبات والتحقق منها ومنع التكرار، ثم تحليل ذكي للردود المكتوبة يستخرج المهارات والثغرات وأسئلة المقابلة، ثم توجيه الطلب إلى أحد مسارات المراجعة الثلاثة، ثم رسائل بريد مرتبطة بكل حالة، ثم متابعة الحضور والتكليفات، وأخيراً تقرير أسبوعي للإدارة.

يعمل النظام كاملاً دون أي مفاتيح خارجية: المحلل المحلي يعمل بقواعد واضحة ويعطي نفس النتيجة لكل طلب، والبريد والجداول لها نسخ محلية. التكاملات الحقيقية (OpenAI وGmail وGoogle Sheets) مكتوبة ولكنها لم تُشغّل في هذه البيئة، وهذا مذكور بوضوح في الجدول أعلاه.

قرارات القبول والرفض بشرية فقط: الكود يرفض أي تغيير حالة من غير مراجع بشري، ويرفض إرسال بريد القبول أو الرفض بدون تغيير حالة بشري. التشغيل بأمر واحد: `./demo.sh`، والاختبارات: `./run_tests.sh` (70 اختباراً ناجحاً).
