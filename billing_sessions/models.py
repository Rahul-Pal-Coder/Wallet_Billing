"""Consultation session and per-minute billing record models."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class ConsultationSession(models.Model):
    """Represents a paid 1:1 consultation session and its billing state."""

    class Status(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        ASSIGNED = "assigned", "Assigned"
        ACCEPTED_BY_PROVIDER = "accepted_by_provider", "Accepted by Provider"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class EndedBy(models.TextChoices):
        USER = "user", "User"
        PROVIDER = "provider", "Provider"
        SYSTEM = "system", "System"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="client_sessions",
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="provider_sessions",
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.UNASSIGNED,
        db_index=True,
    )
    per_minute_cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    topic = models.CharField(max_length=255, blank=True)

    assigned_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    ended_by = models.CharField(
        max_length=16,
        choices=EndedBy.choices,
        null=True,
        blank=True,
    )
    end_reason = models.CharField(max_length=255, blank=True)

    billed_minutes = models.PositiveIntegerField(default=0)
    billable_seconds = models.PositiveIntegerField(default=0)
    total_billed = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status="in_progress"),
                name="unique_active_session_per_user",
            ),
            models.CheckConstraint(
                condition=models.Q(total_billed__gte=Decimal("0.00")),
                name="session_total_billed_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(per_minute_cost__gt=Decimal("0.00")),
                name="session_per_minute_cost_positive",
            ),
        ]

    @property
    def ended_summary(self) -> str | None:
        if not self.ended_by:
            return None
        if self.end_reason:
            return f"{self.ended_by} : {self.end_reason}"
        return self.ended_by

    def __str__(self) -> str:
        return f"Session#{self.id}({self.status})"


class SessionBillingRecord(models.Model):
    """
    Records each individual billed minute for a session.

    The unique constraint on (session, minute_number) guarantees at the database
    level that the same billable minute can never be charged twice.
    """

    session = models.ForeignKey(
        ConsultationSession,
        on_delete=models.CASCADE,
        related_name="billing_records",
    )
    minute_number = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    billed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["minute_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "minute_number"],
                name="unique_minute_charge_per_session",
            ),
        ]

    def __str__(self) -> str:
        return f"Session#{self.session_id} minute {self.minute_number}: {self.amount}"
