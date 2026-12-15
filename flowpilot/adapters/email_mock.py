"""Offline email adapter.

Writes every message as a JSON file under the outbox directory and returns a
``mock://`` reference. The database row (written by the email service) is the
authoritative delivery log.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..timeutil import now_utc
from .base import EmailMessage, SendResult
from .resilience import call_with_retries


class MockEmailSender:
    provider_name = "mock"

    def __init__(
        self,
        outbox_dir: str | Path,
        *,
        attempts: int = 3,
        base_delay: float = 0.2,
        fail_times: int = 0,
    ) -> None:
        self.outbox_dir = Path(outbox_dir)
        self.attempts = attempts
        self.base_delay = base_delay
        self.fail_times = fail_times

    def _write(self, message: EmailMessage) -> SendResult:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("mock SMTP transport unavailable")
        self.outbox_dir.mkdir(parents=True, exist_ok=True)
        stamp = now_utc().strftime("%Y%m%dT%H%M%S%f")
        digest = hashlib.sha256(message.to.encode("utf-8")).hexdigest()[:8]
        filename = f"{stamp}-{message.template_key}-{digest}.json"
        path = self.outbox_dir / filename
        path.write_text(
            json.dumps(
                {
                    "to": message.to,
                    "subject": message.subject,
                    "body": message.body,
                    "template_key": message.template_key,
                    "application_id": message.application_id,
                    "student_id": message.student_id,
                    "status_change_id": message.status_change_id,
                    "meta": message.meta,
                    "sent_at": now_utc().isoformat(timespec="seconds"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return SendResult(
            provider=self.provider_name,
            reference=f"mock://outbox/{filename}",
            state="sent",
            attempts=1,
        )

    def send(self, message: EmailMessage) -> SendResult:
        result, attempts = call_with_retries(
            lambda: self._write(message),
            label="mock_email.send",
            attempts=self.attempts,
            base_delay=self.base_delay,
        )
        return SendResult(
            provider=result.provider,
            reference=result.reference,
            state=result.state,
            attempts=attempts,
        )
