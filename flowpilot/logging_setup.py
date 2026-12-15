"""Logging configuration.

Applicant personal data never reaches a log line. Services log identifiers
(``application_id``, ``student_id``) and counters only.
"""

from __future__ import annotations

import logging
import sys

LOGGER_NAME = "flowpilot"
_CONFIGURED = False


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure the package logger once and return it."""
    global _CONFIGURED
    logger = logging.getLogger(LOGGER_NAME)
    if not _CONFIGURED:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        logger.addHandler(handler)
        logger.propagate = False
        _CONFIGURED = True
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """Return a child logger of the package logger."""
    if name:
        return logging.getLogger(f"{LOGGER_NAME}.{name}")
    return logging.getLogger(LOGGER_NAME)


def mask_email(address: str) -> str:
    """Mask an email address so it can be referenced safely in a log line."""
    local, _, domain = address.partition("@")
    if not domain:
        return "***"
    keep = local[:1]
    return f"{keep}***@{domain}"
