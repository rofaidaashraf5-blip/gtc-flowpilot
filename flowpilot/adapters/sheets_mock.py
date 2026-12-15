"""SQLite-backed spreadsheet mirror.

Mirrors the same tables as the working store, so switching to the Google Sheets
adapter changes only the transport, not the schema.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..db import get_database
from ..timeutil import now_iso
from .sheets_schema import (
    APPLICATION_COLUMNS,
    APPLICATIONS_SHEET,
    REPORT_COLUMNS,
    REPORTS_SHEET,
    STUDENT_COLUMNS,
    STUDENTS_SHEET,
    order_row,
)


class MockSheetsStore:
    provider_name = "mock"

    def __init__(self, database=None) -> None:
        self._database = database

    @property
    def database(self):
        return self._database or get_database()

    def _upsert(self, sheet: str, row_key: str, payload: dict[str, Any]) -> None:
        self.database.execute(
            "INSERT INTO sheets_mirror (sheet, row_key, payload, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(sheet, row_key) DO UPDATE SET payload = excluded.payload, "
            "updated_at = excluded.updated_at",
            (sheet, row_key, json.dumps(payload, sort_keys=True), now_iso()),
        )

    def _fetch(self, sheet: str, row_key: str) -> dict[str, Any]:
        row = self.database.query_one(
            "SELECT payload FROM sheets_mirror WHERE sheet = ? AND row_key = ?", (sheet, row_key)
        )
        return json.loads(row["payload"]) if row else {}

    def mirror_application(self, row: dict[str, Any]) -> None:
        payload = order_row(APPLICATION_COLUMNS, row)
        self._upsert(APPLICATIONS_SHEET, str(payload["application_id"]), payload)

    def update_application_status(self, application_id: str, status: str) -> None:
        payload = self._fetch(APPLICATIONS_SHEET, application_id)
        if not payload:
            payload = order_row(APPLICATION_COLUMNS, {"application_id": application_id})
        payload["status"] = status
        self._upsert(APPLICATIONS_SHEET, application_id, payload)

    def mirror_student(self, row: dict[str, Any]) -> None:
        payload = order_row(STUDENT_COLUMNS, row)
        self._upsert(STUDENTS_SHEET, str(payload["student_id"]), payload)

    def mirror_report(self, row: dict[str, Any]) -> None:
        payload = order_row(REPORT_COLUMNS, row)
        self._upsert(REPORTS_SHEET, str(payload["report_code"]), payload)

    def read_sheet(self, sheet: str) -> list[dict[str, Any]]:
        rows = self.database.query(
            "SELECT payload FROM sheets_mirror WHERE sheet = ? ORDER BY row_key", (sheet,)
        )
        return [json.loads(row["payload"]) for row in rows]

    def export_csv(self, directory: str | Path) -> list[Path]:
        """Write every mirrored sheet to CSV, so the mirror can be inspected like a spreadsheet."""
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        columns_by_sheet = {
            APPLICATIONS_SHEET: APPLICATION_COLUMNS,
            STUDENTS_SHEET: STUDENT_COLUMNS,
            REPORTS_SHEET: REPORT_COLUMNS,
        }
        written: list[Path] = []
        for sheet, columns in columns_by_sheet.items():
            rows = self.read_sheet(sheet)
            path = target / f"{sheet.lower()}.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(columns))
                writer.writeheader()
                for row in rows:
                    writer.writerow({column: row.get(column, "") for column in columns})
            written.append(path)
        return written
