"""Serializers for consultation session lifecycle and billing responses."""

from decimal import Decimal

from rest_framework import serializers

from billing_sessions.models import ConsultationSession, SessionBillingRecord


class SessionBillingRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = SessionBillingRecord
        fields = ("id", "minute_number", "amount", "billed_at")
        read_only_fields = fields


class ConsultationSessionSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    provider_id = serializers.IntegerField(source="provider.id", read_only=True, allow_null=True)
    ended_summary = serializers.CharField(read_only=True, allow_null=True)
    billing_records = SessionBillingRecordSerializer(many=True, read_only=True)

    class Meta:
        model = ConsultationSession
        fields = (
            "id",
            "user_id",
            "provider_id",
            "status",
            "per_minute_cost",
            "topic",
            "assigned_at",
            "accepted_at",
            "started_at",
            "ended_at",
            "ended_by",
            "end_reason",
            "ended_summary",
            "billed_minutes",
            "billable_seconds",
            "total_billed",
            "created_at",
            "updated_at",
            "billing_records",
        )
        read_only_fields = fields


class SessionCreateSerializer(serializers.Serializer):
    per_minute_cost = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=Decimal("0.01"),
    )
    topic = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class SessionAssignSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(min_value=1)
    use_provider_rate = serializers.BooleanField(required=False, default=False)
