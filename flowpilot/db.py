"""SQLite storage layer.

SQLite is the working store so the whole demo runs anywhere with no external
service. ``flowpilot/adapters/sheets_mock.py`` mirrors the same tables as a
spreadsheet so the Sheets adapter has an identical schema.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from .config import get_settings
from .logging_setup import get_logger

LOGGER = get_logger("db")

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    track TEXT NOT NULL,
    university TEXT NOT NULL,
    major TEXT NOT NULL,
    graduation_year INTEGER NOT NULL,
    city TEXT NOT NULL,
    linkedin_url TEXT,
    portfolio_url TEXT,
    technical_background TEXT NOT NULL,
    project_experience TEXT NOT NULL,
    motivation TEXT NOT NULL,
    weekly_hours INTEGER NOT NULL,
    heard_about TEXT,
    status TEXT NOT NULL DEFAULT 'submitted',
    review_queue TEXT,
    analysis_status TEXT NOT NULL DEFAULT 'pending',
    ai_recommendation TEXT,
    dedupe_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (email, track)
);
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications (status);
CREATE INDEX IF NOT EXISTS idx_applications_track ON applications (track);

CREATE TABLE IF NOT EXISTS application_analysis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL UNIQUE REFERENCES applications (application_id) ON DELETE CASCADE,
    applicant_summary TEXT NOT NULL,
    technical_skills TEXT NOT NULL,
    relevant_experience TEXT NOT NULL,
    strengths TEXT NOT NULL,
    skill_gaps TEXT NOT NULL,
    track_relevance REAL NOT NULL,
    suggested_interview_questions TEXT NOT NULL,
    review_recommendation TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS status_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL REFERENCES applications (application_id) ON DELETE CASCADE,
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    actor TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_status_changes_app ON status_changes (application_id);

CREATE TABLE IF NOT EXISTS review_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL REFERENCES applications (application_id) ON DELETE CASCADE,
    queue TEXT NOT NULL,
    assigned_at TEXT NOT NULL,
    reviewer TEXT,
    state TEXT NOT NULL DEFAULT 'pending',
    UNIQUE (application_id, queue)
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL UNIQUE,
    application_id TEXT REFERENCES applications (application_id),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    track TEXT NOT NULL,
    cohort TEXT NOT NULL,
    enrolled_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    last_activity_at TEXT
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL REFERENCES students (student_id) ON DELETE CASCADE,
    session_date TEXT NOT NULL,
    session_topic TEXT NOT NULL,
    state TEXT NOT NULL,
    UNIQUE (student_id, session_date)
);

CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL REFERENCES students (student_id) ON DELETE CASCADE,
    assignment_code TEXT NOT NULL,
    title TEXT NOT NULL,
    due_date TEXT NOT NULL,
    submitted_at TEXT,
    grade REAL,
    UNIQUE (student_id, assignment_code)
);

CREATE TABLE IF NOT EXISTS student_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL REFERENCES students (student_id) ON DELETE CASCADE,
    activity_date TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    minutes INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT,
    student_id TEXT,
    template_key TEXT NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    provider TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    error TEXT,
    status_change_id INTEGER REFERENCES status_changes (id),
    dedupe_key TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_emails_app ON emails (application_id);
CREATE INDEX IF NOT EXISTS idx_emails_template ON emails (template_key);
CREATE INDEX IF NOT EXISTS idx_emails_dedupe ON emails (dedupe_key);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_code TEXT NOT NULL UNIQUE,
    week_start TEXT NOT NULL,
    week_end TEXT NOT NULL,
    metrics TEXT NOT NULL,
    summary TEXT NOT NULL,
    provider TEXT NOT NULL,
    created_at TEXT NOT NULL,
    emailed_to TEXT,
    email_state TEXT
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow TEXT NOT NULL,
    run_ref TEXT NOT NULL,
    state TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    items_processed INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    details TEXT
);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_started ON workflow_runs (started_at);

CREATE TABLE IF NOT EXISTS sheets_mirror (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet TEXT NOT NULL,
    row_key TEXT NOT NULL,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (sheet, row_key)
);

CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""


class Database:
    """Thin SQLite wrapper with row factories and a transaction helper."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = str(path) if path is not None else get_settings().database_path
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialise(self) -> None:
        with self.connect() as connection:
            connection.executescript(SCHEMA)
        LOGGER.debug("database initialised path=%s", self.path)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    @contextmanager
    def reader(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.reader() as connection:
            cursor = connection.execute(sql, params)
            return cursor.lastrowid or 0

    def execute_many(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        with self.reader() as connection:
            connection.executemany(sql, list(rows))

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.reader() as connection:
            return list(connection.execute(sql, params).fetchall())

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.reader() as connection:
            return connection.execute(sql, params).fetchone()

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.query_one(sql, params)
        if row is None:
            return None
        return row[0]

    def next_counter(self, name: str, connection: sqlite3.Connection | None = None) -> int:
        """Atomically increment and return a named counter."""
        sql_upsert = (
            "INSERT INTO counters (name, value) VALUES (?, 1) "
            "ON CONFLICT(name) DO UPDATE SET value = value + 1"
        )
        if connection is not None:
            connection.execute(sql_upsert, (name,))
            row = connection.execute(
                "SELECT value FROM counters WHERE name = ?", (name,)
            ).fetchone()
            return int(row[0])
        with self.transaction() as tx:
            tx.execute(sql_upsert, (name,))
            row = tx.execute("SELECT value FROM counters WHERE name = ?", (name,)).fetchone()
            return int(row[0])

    def reset(self) -> None:
        """Drop every table and rebuild the schema. Used by the demo and tests."""
        tables = [
            "emails",
            "reports",
            "workflow_runs",
            "status_changes",
            "review_assignments",
            "application_analysis",
            "attendance",
            "assignments",
            "student_activity",
            "students",
            "applications",
            "sheets_mirror",
            "counters",
        ]
        with self.connect() as connection:
            for table in tables:
                connection.execute(f"DROP TABLE IF EXISTS {table}")
            connection.executescript(SCHEMA)


_DATABASE: Database | None = None


def get_database(refresh: bool = False) -> Database:
    """Return the process database handle."""
    global _DATABASE
    if _DATABASE is None or refresh:
        _DATABASE = Database()
        _DATABASE.initialise()
    return _DATABASE


def reset_database_handle() -> None:
    global _DATABASE
    _DATABASE = None
