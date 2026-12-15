"""Application and student identifier generation.

Format: ``GTC-<year>-<track code>-<sequence>``, for example ``GTC-2026-AIA-0007``.
Sequences are per year and per track, allocated inside a transaction so two
concurrent submissions cannot receive the same identifier.
"""

from __future__ import annotations

import sqlite3

from .db import Database
from .domain import TRACK_CODES

APPLICATION_PREFIX = "GTC"
STUDENT_PREFIX = "GTC-STU"


def next_application_id(
    database: Database,
    track: str,
    year: int,
    connection: sqlite3.Connection | None = None,
) -> str:
    if track not in TRACK_CODES:
        raise KeyError(f"unknown track: {track}")
    counter_name = f"application:{year}:{track}"
    sequence = database.next_counter(counter_name, connection=connection)
    return f"{APPLICATION_PREFIX}-{year}-{TRACK_CODES[track]}-{sequence:04d}"


def next_student_id(database: Database, connection: sqlite3.Connection | None = None) -> str:
    sequence = database.next_counter("student", connection=connection)
    return f"{STUDENT_PREFIX}-{sequence:04d}"
