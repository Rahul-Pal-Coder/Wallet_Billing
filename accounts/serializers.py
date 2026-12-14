"""Serializers for user registration, authentication, and profiles."""

from decimal import Decimal

from rest_framework import serializers

from accounts.models import User


class UserSerializer(serializers.ModelSerializer):
    """Public representation of an authenticated user or provider."""

    class Meta:
        model = User
        fields = ("id", "username", "email", "role", "per_minute_rate", "date_joined")
        read_only_fields = fields


class RegisterSerializer(serializers.ModelSerializer):
    """Creates a USER or PROVIDER account with validated credentials and role."""

    password = serializers.CharField(write_only=True, min_length=8)
    role = serializers.ChoiceField(choices=User.Role.choices, default=User.Role.USER)
    per_minute_rate = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        default=Decimal("50.00"),
        min_value=Decimal("0.01"),
    )

    class Meta:
        model = User
        fields = ("id", "username", "email", "password", "role", "per_minute_rate")

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User.objects.create_user(password=password, **validated_data)
        return user
