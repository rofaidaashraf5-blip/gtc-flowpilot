"""Gmail adapter (real implementation).

Sends through the Gmail API using a service account with domain-wide
delegation, or an authorised user credential file. Requires
``google-api-python-client`` and ``google-auth``; the imports are lazy so the
mock-only demo does not need them.

This path was never executed in this repository's build environment: no Google
credentials were available. See the README status table.
"""

from __future__ import annotations

import base64
from email.message import EmailMessage as MimeMessage
from pathlib import Path

from .base import EmailMessage, SendResult
from .resilience import call_with_retries

SCOPES = ("https://www.googleapis.com/auth/gmail.send",)


class GmailEmailSender:
    provider_name = "gmail"

    def __init__(
        self,
        *,
        credentials_path: str,
        sender: str,
        delegated_user: str = "",
        attempts: int = 3,
        base_delay: float = 0.2,
    ) -> None:
        if not credentials_path or not sender:
            raise RuntimeError(
                "FLOWPILOT_EMAIL_PROVIDER=gmail requires FLOWPILOT_GMAIL_CREDENTIALS_PATH "
                "and FLOWPILOT_GMAIL_SENDER"
            )
        self.credentials_path = Path(credentials_path)
        self.sender = sender
        self.delegated_user = delegated_user or sender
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
        ).with_subject(self.delegated_user)
        self._service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        return self._service

    def _send_once(self, message: EmailMessage) -> SendResult:
        service = self._build_service()
        mime = MimeMessage()
        mime["To"] = message.to
        mime["From"] = self.sender
        mime["Subject"] = message.subject
        mime.set_content(message.body)
        encoded = base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")
        sent = (
            service.users()
            .messages()
            .send(userId="me", body={"raw": encoded})
            .execute()
        )
        return SendResult(
            provider=self.provider_name,
            reference=f"gmail://{sent.get('id', 'unknown')}",
            state="sent",
            attempts=1,
        )

    def send(self, message: EmailMessage) -> SendResult:
        result, attempts = call_with_retries(
            lambda: self._send_once(message),
            label="gmail.send",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )
        return SendResult(
            provider=result.provider,
            reference=result.reference,
            state=result.state,
            attempts=attempts,
        )
