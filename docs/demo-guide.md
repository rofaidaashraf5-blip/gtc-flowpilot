# Demo guide

Everything here runs offline. No API key, no Google account, no network access.

## One command

```bash
./demo.sh
```

The script creates `.venv` on the first run, installs `requirements.txt`, copies `.env.example` to `.env`, seeds the programme, runs the ten-step scenario, and writes the output to `docs/demo-run-output.txt`.

If you already have the dependencies installed you can run the scenario directly:

```bash
python -m flowpilot.demo          # rebuild the demo database and run
python -m flowpilot.demo --keep-data   # run against the existing database
```

## The ten steps, and what to check

| Step | What happens | What you should see |
| --- | --- | --- |
| 1 | Twelve applicants are submitted through the real services, analysed, routed; four are accepted and enrolled with backdated attendance and assignments | `applications created 12`, `students enrolled 4` |
| 2 | One new application is submitted | A new ID such as `GTC-2026-AIA-0005`, `confirmation email sent` |
| 3 | The same application is submitted again | `rejected as expected -> existing application GTC-2026-AIA-0005` |
| 4 | The offline analyzer reads the answers | Relevance around `0.83`, recommendation `advance_to_review`, eight skills, interview questions naming the skills |
| 5 | The application is routed | `review_queue_ai_automation`, queue load for all three tracks |
| 6 | Two human decisions are recorded | `submitted -> under_review`, `under_review -> shortlisted`, both with a sent email; the shortlist email body is printed |
| 7 | Three rules are exercised | A `system` role cannot change a status, an invalid transition is refused, an offer email without a status change is refused |
| 8 | The journey finishes and the student is enrolled | `interview_scheduled -> accepted`, `GTC-STU-0005`, progress percentage |
| 9 | The three monitoring jobs run | Reminders and overdue notices skipped inside their cooldown, the inactive student flagged |
| 10 | The weekly report is generated and emailed | Report code, the nineteen metrics, the narrative, `sent to operations@gtc.example` |

## The dashboard

With the API and the dashboard running:

```bash
./run_api.sh
./run_dashboard.sh
```

Open <http://127.0.0.1:8501>. The five sections are also reachable directly:

- <http://127.0.0.1:8501/?section=Pipeline%20Overview>
- <http://127.0.0.1:8501/?section=Review%20Queues>
- <http://127.0.0.1:8501/?section=Student%20Monitoring>
- <http://127.0.0.1:8501/?section=Weekly%20Reports>
- <http://127.0.0.1:8501/?section=System%20Health>

Screenshots of all five sections, captured from the running app after the demo run, are in `screenshots/`.

## Things worth trying yourself

1. **Watch the human-only rule hold.** In the Review Queues section, pick a `submitted` application and move it to `under_review`, then to `shortlisted`. Each move writes a status change row, sends one email, and appears in the status history.
2. **Break the duplicate protection.** Submit the form at <http://127.0.0.1:8000/apply> twice with the same email and track. The second submission returns 409 with the existing application ID.
3. **Read the email log.** Every message is in the `emails` table and, for the mock adapter, in `outbox/` as a JSON file with the rendered subject and body.
4. **Inspect the sheet mirror.** `python -c "from flowpilot.adapters.sheets_mock import MockSheetsStore; MockSheetsStore().export_csv('data/sheets')"` writes `applications.csv`, `students.csv` and `weeklyreports.csv` with the same columns the Google Sheets adapter writes.
5. **Run the jobs by hand.** `curl -X POST -H "X-API-Key: admin-local-key" http://127.0.0.1:8000/api/jobs/inactivity-detection`. With the reviewer key the same call returns 403.
6. **Check the run log.** System Health shows every workflow with its state, item count and error, including any failed email attempt.

## Switching an adapter to the real provider

```bash
pip install -r requirements-integrations.txt
export FLOWPILOT_AI_PROVIDER=openai
export FLOWPILOT_OPENAI_API_KEY=...
```

or

```bash
export FLOWPILOT_EMAIL_PROVIDER=gmail
export FLOWPILOT_GMAIL_CREDENTIALS_PATH=/path/to/service-account.json
export FLOWPILOT_GMAIL_SENDER=internships@your-domain.example
export FLOWPILOT_GMAIL_DELEGATED_USER=internships@your-domain.example
```

The adapters refuse to start without their credentials, so a misconfiguration fails immediately instead of quietly falling back to a mock. None of these paths were executed in the build environment.
