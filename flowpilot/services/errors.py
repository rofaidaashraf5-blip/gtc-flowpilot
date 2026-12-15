"""Service-level exceptions mapped to HTTP responses by the API layer."""

from __future__ import annotations


class FlowPilotError(Exception):
    """Base class for handled service failures."""


class DuplicateApplication(FlowPilotError):
    def __init__(self, existing_application_id: str) -> None:
        self.existing_application_id = existing_application_id
        super().__init__(
            f"an application for this email and track already exists: {existing_application_id}"
        )


class NotFound(FlowPilotError):
    def __init__(self, entity: str, key: str) -> None:
        self.entity = entity
        self.key = key
        super().__init__(f"{entity} not found: {key}")


class InvalidTransition(FlowPilotError):
    def __init__(self, current: str, requested: str) -> None:
        self.current = current
        self.requested = requested
        super().__init__(f"cannot move an application from {current} to {requested}")


class NotAuthorised(FlowPilotError):
    """Raised when an action requires a human role that the caller does not hold."""


class RuleViolation(FlowPilotError):
    """Raised when a business rule blocks an action."""


class EmailDeliveryFailed(FlowPilotError):
    def __init__(self, template_key: str, reason: str) -> None:
        self.template_key = template_key
        super().__init__(f"email {template_key} could not be delivered: {reason}")
