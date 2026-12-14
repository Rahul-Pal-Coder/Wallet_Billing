"""Serializers for wallet balance, ledger history, and mock recharge endpoints."""

from decimal import Decimal

from rest_framework import serializers

from wallet.models import RechargeTransaction, Wallet, WalletTransaction


class WalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletTransaction
        fields = (
            "id",
            "transaction_type",
            "amount",
            "balance_after",
            "session_id",
            "description",
            "created_at",
        )
        read_only_fields = fields


class WalletSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    transactions = WalletTransactionSerializer(many=True, read_only=True)

    class Meta:
        model = Wallet
        fields = ("id", "user_id", "username", "balance", "updated_at", "transactions")
        read_only_fields = fields


class RechargeTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RechargeTransaction
        fields = (
            "id",
            "user_id",
            "amount",
            "reference",
            "status",
            "created_at",
            "completed_at",
        )
        read_only_fields = fields


class RechargeInitiateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    reference = serializers.CharField(max_length=128, required=False, allow_blank=True)


class RechargeWebhookSerializer(serializers.Serializer):
    reference = serializers.CharField(max_length=128)
    status = serializers.ChoiceField(
        choices=[
            RechargeTransaction.Status.SUCCESS,
            RechargeTransaction.Status.FAILED,
        ]
    )
