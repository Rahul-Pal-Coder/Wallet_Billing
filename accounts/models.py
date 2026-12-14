"""Custom user model supporting distinct USER and PROVIDER roles."""

from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.core.validators import MinValueValidator
from django.db import models


class User(AbstractUser):
    """Application user with an explicit consultation role."""

    class Role(models.TextChoices):
        USER = "USER", "User"
        PROVIDER = "PROVIDER", "Provider"

    role = models.CharField(
        max_length=16,
        choices=Role.choices,
        default=Role.USER,
        db_index=True,
    )
    per_minute_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("50.00"),
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Default per-minute consultation rate when acting as a PROVIDER.",
    )

    @property
    def is_client_user(self) -> bool:
        return self.role == self.Role.USER

    @property
    def is_provider(self) -> bool:
        return self.role == self.Role.PROVIDER

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"
