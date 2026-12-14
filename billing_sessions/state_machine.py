"""Explicit consultation session lifecycle state machine."""

from billing_sessions.models import ConsultationSession
from config.exceptions import InvalidStateTransitionError

Status = ConsultationSession.Status

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    Status.UNASSIGNED: {Status.ASSIGNED, Status.CANCELLED},
    Status.ASSIGNED: {Status.ACCEPTED_BY_PROVIDER, Status.CANCELLED},
    Status.ACCEPTED_BY_PROVIDER: {Status.IN_PROGRESS, Status.CANCELLED},
    Status.IN_PROGRESS: {Status.COMPLETED},
    Status.COMPLETED: set(),
    Status.CANCELLED: set(),
}


def validate_transition(current_status: str, target_status: str) -> None:
    """Validate that a transition from current_status to target_status is permitted."""
    allowed = ALLOWED_TRANSITIONS.get(current_status, set())
    if target_status not in allowed:
        raise InvalidStateTransitionError(
            message=f"Invalid state transition from '{current_status}' to '{target_status}'.",
            current_status=current_status,
            target_status=target_status,
        )
