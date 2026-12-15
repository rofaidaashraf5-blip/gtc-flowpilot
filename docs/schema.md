# Data model

The working store is SQLite (`flowpilot/db.py`). The schema is created on first use, so there is no migration step for the demo. The spreadsheet mirror in `sheets_mirror` uses the column sets in `flowpilot/adapters/sheets_schema.py`, which are the same columns the Google Sheets adapter writes.

## applications

One row per submitted application.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | integer | Primary key |
| `application_id` | text, unique | `GTC-<year>-<track code>-<sequence>`, for example `GTC-2026-AIA-0007` |
| `full_name`, `email`, `phone` | text | Applicant contact details |
| `track` | text | `ai_automation`, `data_analytics` or `web_development` |
| `university`, `major`, `graduation_year`, `city` | | Study details |
| `linkedin_url`, `portfolio_url` | text, nullable | Optional links |
| `technical_background`, `project_experience`, `motivation` | text | The free-text answers the analyzer reads |
| `weekly_hours` | integer | 1 to 40 |
| `heard_about` | text, nullable | Optional source |
| `status` | text | One of the six statuses; defaults to `submitted` |
| `review_queue` | text | The queue that belongs to the track |
| `analysis_status` | text | `pending`, `complete` or `failed` |
| `ai_recommendation` | text, nullable | Copied from the analysis for quick filtering |
| `dedupe_hash` | text, unique | SHA-256 of `email|track`; blocks duplicates |
| `created_at`, `updated_at` | text | UTC ISO-8601 |

There is also a unique constraint on `(email, track)` as a second line of defence.

## application_analysis

One row per analysed application, keyed by `application_id`.

| Column | Type | Notes |
| --- | --- | --- |
| `applicant_summary` | text | Short narrative for the reviewer |
| `technical_skills` | text | JSON array of skill labels |
| `relevant_experience` | text | JSON array of experience statements |
| `strengths` | text | JSON array |
| `skill_gaps` | text | JSON array |
| `track_relevance` | real | 0.00 to 1.00 |
| `suggested_interview_questions` | text | JSON array |
| `review_recommendation` | text | `advance_to_review`, `hold_for_clarification` or `needs_more_evidence` |
| `provider`, `model` | text | Which adapter produced it, for example `offline` / `rules-v1` |
| `created_at` | text | UTC ISO-8601 |

## status_changes

The audit trail of human decisions. Acceptance and rejection emails reference a row here.

| Column | Type | Notes |
| --- | --- | --- |
| `application_id` | text | Foreign key |
| `from_status`, `to_status` | text | The transition that happened |
| `actor` | text | The reviewer's name |
| `actor_role` | text | `reviewer` or `admin`; the service refuses anything else |
| `note` | text | Reviewer's reason, internal only |
| `created_at` | text | UTC ISO-8601 |

## review_assignments

| Column | Type | Notes |
| --- | --- | --- |
| `application_id`, `queue` | text | Unique together, so routing twice is harmless |
| `assigned_at` | text | |
| `reviewer` | text, nullable | Filled when the reviewer records a decision |
| `state` | text | `pending` or `reviewed` |

## students

| Column | Type | Notes |
| --- | --- | --- |
| `student_id` | text, unique | `GTC-STU-0001` |
| `application_id` | text, nullable | The accepted application it came from |
| `full_name`, `email`, `track`, `cohort` | text | |
| `enrolled_at`, `last_activity_at` | text | UTC ISO-8601 |
| `status` | text | `active` by default |

## attendance

| Column | Type | Notes |
| --- | --- | --- |
| `student_id` | text | Foreign key |
| `session_date` | text | `YYYY-MM-DD`, unique with `student_id` |
| `session_topic` | text | |
| `state` | text | `present`, `absent` or `excused` |

## assignments

| Column | Type | Notes |
| --- | --- | --- |
| `student_id`, `assignment_code` | text | Unique together |
| `title` | text | |
| `due_date` | text | `YYYY-MM-DD` |
| `submitted_at` | text, nullable | Null means not submitted |
| `grade` | real, nullable | 0 to 100 |

## student_activity

Optional extra activity signal (minutes per day) used by the inactivity calculation alongside attendance and submissions.

## emails

Every send attempt, successful or not.

| Column | Type | Notes |
| --- | --- | --- |
| `application_id`, `student_id` | text, nullable | Who the message is about |
| `template_key` | text | `application_received`, `status_shortlisted`, `assignment_reminder`, ... |
| `recipient`, `subject`, `body` | text | The rendered message |
| `provider` | text | `mock` or `gmail` |
| `state` | text | `sent` or `failed` |
| `attempts` | integer | Retries used |
| `error` | text, nullable | Why it failed |
| `status_change_id` | integer, nullable | Set when a human status change caused the message |
| `dedupe_key` | text, nullable | Stops reminder duplicates inside the cooldown |
| `created_at` | text | UTC ISO-8601 |

## reports

| Column | Type | Notes |
| --- | --- | --- |
| `report_code` | text, unique | `GTC-WR-<week start>` |
| `week_start`, `week_end` | text | Monday to Sunday |
| `metrics` | text | JSON object with the nineteen metrics |
| `summary` | text | The written narrative |
| `provider` | text | Which AI adapter wrote it |
| `emailed_to`, `email_state` | text | Delivery record |
| `created_at` | text | |

## workflow_runs

The run log behind System Health.

| Column | Type | Notes |
| --- | --- | --- |
| `workflow` | text | `application_submission`, `ai_analysis`, `routing`, `status_communication`, `email_delivery`, `student_enrolment`, `assignment_reminders`, `overdue_notices`, `inactivity_detection`, `weekly_report` |
| `run_ref` | text | Short random reference |
| `state` | text | `running`, `success` or `failed` |
| `started_at`, `finished_at` | text | |
| `items_processed` | integer | |
| `error` | text, nullable | Non-personal error string |
| `details` | text | JSON with identifiers and counters only |

## sheets_mirror and counters

`sheets_mirror` holds `(sheet, row_key, payload, updated_at)` so the spreadsheet adapter can be inspected offline and exported to CSV. `counters` holds the per-year, per-track sequences that generate application IDs inside a transaction.
