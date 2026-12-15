"""Google Sheets adapter (real implementation).

Appends and updates rows in a spreadsheet with the schema in
``sheets_schema.py``. Requires ``google-api-python-client`` and ``google-auth``;
imports are lazy so the mock-only demo does not need them.

This path was never executed in this repository's build environment: no Google
credentials or spreadsheet ID were available. See the README status table.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .resilience import call_with_retries
from .sheets_schema import (
    APPLICATION_COLUMNS,
    APPLICATIONS_SHEET,
    REPORT_COLUMNS,
    REPORTS_SHEET,
    STUDENT_COLUMNS,
    STUDENTS_SHEET,
    order_row,
)

SCOPES = ("https://www.googleapis.com/auth/spreadsheets",)


class GoogleSheetsStore:
    provider_name = "google"

    def __init__(
        self,
        *,
        spreadsheet_id: str,
        credentials_path: str,
        attempts: int = 3,
        base_delay: float = 0.2,
    ) -> None:
        if not spreadsheet_id or not credentials_path:
            raise RuntimeError(
                "FLOWPILOT_SHEETS_PROVIDER=google requires FLOWPILOT_SHEETS_SPREADSHEET_ID "
                "and FLOWPILOT_SHEETS_CREDENTIALS_PATH"
            )
        self.spreadsheet_id = spreadsheet_id
        self.credentials_path = Path(credentials_path)
        self.attempts = attempts
        self.base_delay = base_delay
        self._service = None

    def _build_service(self):
        if self._service is not None:
            return self._service
        from google.oauth2 import service_account  # type: ignore[import-not-found]
        from googleapiclient.discovery import build  # type: ignore[import-not-found]

        credentials = service_account.Credentials.from_service_account_file(
            str(self.credentials_path), scopes=list(SCOPES)
        )
        self._service = build("sheets", "v4", credentials=credentials, cache_discovery=False)
        return self._service

    def _append(self, sheet: str, columns: tuple[str, ...], row: dict[str, Any]) -> None:
        service = self._build_service()
        ordered = order_row(columns, row)
        values = [[ordered[column] for column in columns]]
        service.spreadsheets().values().append(
            spreadsheetId=self.spreadsheet_id,
            range=f"{sheet}!A1",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": values},
        ).execute()

    def _update_row(self, sheet: str, columns: tuple[str, ...], row_key: str, changes: dict[str, Any]) -> None:
        service = self._build_service()
        existing = (
            service.spreadsheets()
            .values()
            .get(spreadsheetId=self.spreadsheet_id, range=f"{sheet}!A1:{_column_letter(len(columns))}")
            .execute()
            .get("values", [])
        )
        header = existing[0] if existing else list(columns)
        key_column = header.index(columns[0]) if columns[0] in header else 0
        for offset, row in enumerate(existing[1:], start=2):
            if str(row[key_column]) == row_key:
                cells = [{"range": f"{sheet}!{_column_letter(index + 1)}{offset}", "values": [[value]]}
                         for index, column in enumerate(header)
                         if column in changes]
                service.spreadsheets().values().batchUpdate(
                    spreadsheetId=self.spreadsheet_id,
                    body={"valueInputOption": "USER_ENTERED", "data": cells},
                ).execute()
                return
        raise KeyError(f"{row_key} not found in sheet {sheet}")

    def mirror_application(self, row: dict[str, Any]) -> None:
        call_with_retries(
            lambda: self._append(APPLICATIONS_SHEET, APPLICATION_COLUMNS, row),
            label="sheets.append_application",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )

    def update_application_status(self, application_id: str, status: str) -> None:
        call_with_retries(
            lambda: self._update_row(
                APPLICATIONS_SHEET, APPLICATION_COLUMNS, application_id, {"status": status}
            ),
            label="sheets.update_status",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )

    def mirror_student(self, row: dict[str, Any]) -> None:
        call_with_retries(
            lambda: self._append(STUDENTS_SHEET, STUDENT_COLUMNS, row),
            label="sheets.append_student",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )

    def mirror_report(self, row: dict[str, Any]) -> None:
        call_with_retries(
            lambda: self._append(REPORTS_SHEET, REPORT_COLUMNS, row),
            label="sheets.append_report",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )


def _column_letter(index: int) -> str:
    """Convert a 1-based column number to its spreadsheet letter."""
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters
