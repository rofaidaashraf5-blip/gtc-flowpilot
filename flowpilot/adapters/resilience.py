"""Retry helper used around the email, AI and Sheets adapters."""

from __future__ import annotations

import time
from typing import Callable, TypeVar

from .base import AdapterError

T = TypeVar("T")


def call_with_retries(
    operation: Callable[[], T],
    *,
    label: str,
    attempts: int = 3,
    base_delay: float = 0.2,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[T, int]:
    """Run ``operation`` until it succeeds, with exponential backoff.

    Returns the result and the number of attempts used. Raises
    :class:`AdapterError` once the retry budget is spent.
    """
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return operation(), attempt
        except Exception as exc:  # noqa: BLE001 - adapter failures are heterogeneous
            last_error = exc
            if attempt < attempts:
                sleep(base_delay * (2 ** (attempt - 1)))
    raise AdapterError(label, str(last_error), attempts)
