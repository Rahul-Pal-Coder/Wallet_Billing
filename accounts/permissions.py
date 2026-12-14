"""Role-based DRF permission classes."""

from rest_framework.permissions import BasePermission

from accounts.models import User


class IsClientUser(BasePermission):
    """Allows access only to authenticated users with the USER role."""

    message = "Only accounts with the USER role may perform this action."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.USER
        )


class IsProviderUser(BasePermission):
    """Allows access only to authenticated users with the PROVIDER role."""

    message = "Only accounts with the PROVIDER role may perform this action."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.PROVIDER
        )
