"""Atomic wallet operations and idempotent mock recharge handling."""

import uuid
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User
from config.exceptions import DomainValidationError, ResourceNotFoundError
from wallet.models import RechargeTransaction, Wallet, WalletTransaction


def get_or_create_wallet(user: User) -> Wallet:
    """Return the user's wallet, creating it if missing for USER accounts."""
    if user.role != User.Role.USER:
        raise DomainValidationError("Only accounts with the USER role have a billing wallet.")
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return wallet


def initiate_recharge(
    user: User,
    amount: Decimal,
    reference: str | None = None,
) -> RechargeTransaction:
    """Create a pending mock recharge transaction for a USER."""
    if user.role != User.Role.USER:
        raise DomainValidationError("Only USER accounts can initiate wallet recharges.")
    if amount <= Decimal("0.00"):
        raise DomainValidationError("Recharge amount must be greater than 0.")

    get_or_create_wallet(user)
    tx_reference = (reference or "").strip() or f"RCH-{uuid.uuid4().hex[:16].upper()}"

    try:
        return RechargeTransaction.objects.create(
            user=user,
            amount=amount.quantize(Decimal("0.01")),
            reference=tx_reference,
            status=RechargeTransaction.Status.PENDING,
        )
    except IntegrityError as exc:
        raise DomainValidationError(
            f"A recharge transaction with reference '{tx_reference}' already exists."
        ) from exc


def process_recharge_webhook(
    reference: str,
    incoming_status: str,
) -> tuple[RechargeTransaction, bool]:
    """
    Process a mock payment callback idempotently.

    Returns (transaction, wallet_credited) where wallet_credited is True only on
    the first transition from pending -> success.
    """
    if incoming_status not in (
        RechargeTransaction.Status.SUCCESS,
        RechargeTransaction.Status.FAILED,
    ):
        raise DomainValidationError("Webhook status must be either 'success' or 'failed'.")

    with transaction.atomic():
        try:
            tx = (
                RechargeTransaction.objects.select_for_update()
                .select_related("user")
                .get(reference=reference)
            )
        except RechargeTransaction.DoesNotExist as exc:
            raise ResourceNotFoundError(
                f"Recharge transaction '{reference}' was not found."
            ) from exc

        # Terminal state handling: guarantee idempotency on duplicate callbacks
        if tx.status == RechargeTransaction.Status.SUCCESS:
            if incoming_status == RechargeTransaction.Status.SUCCESS:
                return tx, False
            raise DomainValidationError(
                f"Recharge '{reference}' is already 'success' and cannot transition to 'failed'."
            )

        if tx.status == RechargeTransaction.Status.FAILED:
            if incoming_status == RechargeTransaction.Status.FAILED:
                return tx, False
            raise DomainValidationError(
                f"Recharge '{reference}' is already 'failed' and cannot transition to 'success'."
            )

        now = timezone.now()
        if incoming_status == RechargeTransaction.Status.FAILED:
            tx.status = RechargeTransaction.Status.FAILED
            tx.completed_at = now
            tx.save(update_fields=["status", "completed_at", "updated_at"])
            return tx, False

        # Pending -> Success: lock wallet row and credit exactly once
        Wallet.objects.get_or_create(user=tx.user)
        wallet = Wallet.objects.select_for_update().get(user=tx.user)

        wallet.balance = (wallet.balance + tx.amount).quantize(Decimal("0.01"))
        wallet.save(update_fields=["balance", "updated_at"])

        tx.status = RechargeTransaction.Status.SUCCESS
        tx.completed_at = now
        tx.save(update_fields=["status", "completed_at", "updated_at"])

        WalletTransaction.objects.create(
            wallet=wallet,
            transaction_type=WalletTransaction.TransactionType.CREDIT_RECHARGE,
            amount=tx.amount,
            balance_after=wallet.balance,
            recharge_transaction=tx,
            description=f"Mock recharge {tx.reference}",
        )
        return tx, True
