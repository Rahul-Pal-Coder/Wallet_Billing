"""Shared domain exceptions mapped cleanly to DRF HTTP responses."""

from rest_framework import status
from rest_framework.exceptions import APIException


class DomainValidationError(APIException):
    """Base 400 Bad Request exception for business rule violations."""

    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Business rule validation failed."
    default_code = "domain_validation_error"


class InvalidStateTransitionError(DomainValidationError):
    """Raised when a session transition is not allowed from the current state."""

    default_code = "invalid_state_transition"

    def __init__(self, message: str, current_status: str | None = None, target_status: str | None = None):
        detail = {"detail": message, "code": self.default_code}
        if current_status is not None:
            detail["current_status"] = current_status
        if target_status is not None:
            detail["target_status"] = target_status
        super().__init__(detail=detail)


class InsufficientBalanceError(DomainValidationError):
    """Raised when wallet balance cannot satisfy minimum balance requirements."""

    default_code = "insufficient_balance"


class ResourceNotFoundError(APIException):
    """404 Not Found exception for missing domain entities."""

    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "Requested resource was not found."
    default_code = "not_found"
