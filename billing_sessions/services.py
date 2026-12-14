"""Transactional services for session state transitions and per-minute billing."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from billing_sessions.models import ConsultationSession, SessionBillingRecord
from billing_sessions.state_machine import validate_transition
from config.exceptions import (
    DomainValidationError,
    InsufficientBalanceError,
    InvalidStateTransitionError,
    ResourceNotFoundError,
)
from wallet.models import Wallet, WalletTransaction

Status = ConsultationSession.Status
EndedBy = ConsultationSession.EndedBy


@dataclass(frozen=True)
class BillingResult:
    session_id: int
    newly_billed_minutes: int
    amount_charged: Decimal
    billed_minutes: int
    total_billed: Decimal
    wallet_balance: Decimal
    session_ended: bool
    end_reason: str


def _get_locked_session(session_id: int) -> ConsultationSession:
    try:
        return (
            ConsultationSession.objects.select_for_update()
            .select_related("user", "provider")
            .get(pk=session_id)
        )
    except ConsultationSession.DoesNotExist as exc:
        raise ResourceNotFoundError(f"Consultation session {session_id} was not found.") from exc


def create_session(
    user: User,
    per_minute_cost: Decimal | None = None,
    topic: str = "",
) -> ConsultationSession:
    """Create a new unassigned consultation session for a USER."""
    if user.role != User.Role.USER:
        raise PermissionDenied("Only accounts with the USER role can create consultation sessions.")

    cost = (
        per_minute_cost
        if per_minute_cost is not None
        else settings.DEFAULT_PER_MINUTE_COST
    ).quantize(Decimal("0.01"))

    if cost <= Decimal("0.00"):
        raise DomainValidationError("per_minute_cost must be greater than 0.")

    return ConsultationSession.objects.create(
        user=user,
        status=Status.UNASSIGNED,
        per_minute_cost=cost,
        topic=topic.strip(),
    )


def assign_session(
    session_id: int,
    actor: User,
    provider_id: int,
    use_provider_rate: bool = False,
) -> ConsultationSession:
    """Assign a PROVIDER to an unassigned session (unassigned -> assigned)."""
    with transaction.atomic():
        session = _get_locked_session(session_id)

        if not (actor.is_staff or actor.id == session.user_id):
            raise PermissionDenied("Only the session owner or staff may assign a provider.")

        validate_transition(session.status, Status.ASSIGNED)

        try:
            provider = User.objects.get(pk=provider_id)
        except User.DoesNotExist as exc:
            raise ResourceNotFoundError(f"Provider user {provider_id} was not found.") from exc

        if provider.role != User.Role.PROVIDER or not provider.is_active:
            raise DomainValidationError(
                f"User {provider_id} is not an active PROVIDER account."
            )

        session.provider = provider
        if use_provider_rate:
            session.per_minute_cost = provider.per_minute_rate
        session.status = Status.ASSIGNED
        session.assigned_at = timezone.now()
        session.save(
            update_fields=["provider", "per_minute_cost", "status", "assigned_at", "updated_at"]
        )
        return session


def accept_session(session_id: int, provider: User) -> ConsultationSession:
    """Provider accepts an assigned session (assigned -> accepted_by_provider)."""
    with transaction.atomic():
        session = _get_locked_session(session_id)

        if provider.role != User.Role.PROVIDER or session.provider_id != provider.id:
            raise PermissionDenied("Only the assigned provider may accept this session.")

        validate_transition(session.status, Status.ACCEPTED_BY_PROVIDER)

        session.status = Status.ACCEPTED_BY_PROVIDER
        session.accepted_at = timezone.now()
        session.save(update_fields=["status", "accepted_at", "updated_at"])
        return session


def start_session(
    session_id: int,
    user: User,
    now: datetime | None = None,
) -> ConsultationSession:
    """
    Start an accepted session (accepted_by_provider -> in_progress).

    Enforces:
    - Single active (in_progress) session per user.
    - Minimum wallet balance of MIN_START_MINUTES (5) * per_minute_cost.
    - Locks per_minute_cost once started.
    """
    with transaction.atomic():
        session = _get_locked_session(session_id)

        if session.user_id != user.id:
            raise PermissionDenied("Only the session owner may start this session.")

        validate_transition(session.status, Status.IN_PROGRESS)

        has_other_active = (
            ConsultationSession.objects.select_for_update()
            .filter(user=user, status=Status.IN_PROGRESS)
            .exclude(pk=session.pk)
            .exists()
        )
        if has_other_active:
            raise DomainValidationError(
                "User already has an active 'in_progress' consultation session."
            )

        Wallet.objects.get_or_create(user=user)
        wallet = Wallet.objects.select_for_update().get(user=user)

        min_required = (
            Decimal(settings.MIN_START_MINUTES) * session.per_minute_cost
        ).quantize(Decimal("0.01"))

        if wallet.balance < min_required:
            raise InsufficientBalanceError(
                f"Insufficient wallet balance to start session. Minimum required is {min_required} "
                f"({settings.MIN_START_MINUTES} x {session.per_minute_cost}), "
                f"current balance is {wallet.balance}."
            )

        session.status = Status.IN_PROGRESS
        session.started_at = now or timezone.now()
        session.save(update_fields=["status", "started_at", "updated_at"])
        return session


def _bill_locked_session(
    session: ConsultationSession,
    wallet: Wallet,
    current_time: datetime,
) -> BillingResult:
    """
    Core synchronous per-minute billing helper operating on locked session & wallet rows.

    Bills each completed unbilled minute sequentially and halts immediately—ending
    the session—if the wallet cannot cover the next billable minute.
    """
    elapsed_seconds = max(0, int((current_time - session.started_at).total_seconds()))
    elapsed_minutes = elapsed_seconds // 60

    newly_billed = 0
    amount_charged = Decimal("0.00")
    session_ended = False
    end_reason = ""

    for minute_idx in range(session.billed_minutes + 1, elapsed_minutes + 1):
        # Idempotency guard: never charge the same minute twice
        if SessionBillingRecord.objects.filter(
            session=session, minute_number=minute_idx
        ).exists():
            continue

        if wallet.balance < session.per_minute_cost:
            validate_transition(session.status, Status.COMPLETED)
            session.status = Status.COMPLETED
            session.ended_at = current_time
            session.ended_by = EndedBy.SYSTEM
            session.end_reason = "Insufficient Balance"
            session.billable_seconds = elapsed_seconds
            session.save(
                update_fields=[
                    "status",
                    "ended_at",
                    "ended_by",
                    "end_reason",
                    "billable_seconds",
                    "updated_at",
                ]
            )
            session_ended = True
            end_reason = session.end_reason
            break

        wallet.balance = (wallet.balance - session.per_minute_cost).quantize(Decimal("0.01"))
        wallet.save(update_fields=["balance", "updated_at"])

        SessionBillingRecord.objects.create(
            session=session,
            minute_number=minute_idx,
            amount=session.per_minute_cost,
        )
        WalletTransaction.objects.create(
            wallet=wallet,
            transaction_type=WalletTransaction.TransactionType.DEBIT_SESSION,
            amount=session.per_minute_cost,
            balance_after=wallet.balance,
            session=session,
            description=f"Session #{session.id} minute {minute_idx}",
        )

        session.billed_minutes = minute_idx
        session.total_billed = (session.total_billed + session.per_minute_cost).quantize(
            Decimal("0.01")
        )
        session.billable_seconds = elapsed_seconds
        session.save(
            update_fields=[
                "billed_minutes",
                "total_billed",
                "billable_seconds",
                "updated_at",
            ]
        )
        newly_billed += 1
        amount_charged = (amount_charged + session.per_minute_cost).quantize(Decimal("0.01"))

    if not session_ended and session.billable_seconds != elapsed_seconds:
        session.billable_seconds = elapsed_seconds
        session.save(update_fields=["billable_seconds", "updated_at"])

    return BillingResult(
        session_id=session.id,
        newly_billed_minutes=newly_billed,
        amount_charged=amount_charged,
        billed_minutes=session.billed_minutes,
        total_billed=session.total_billed,
        wallet_balance=wallet.balance,
        session_ended=session_ended,
        end_reason=end_reason,
    )


def bill_session(
    session_id: int,
    actor: User | None = None,
    now: datetime | None = None,
) -> BillingResult:
    """Trigger per-minute billing for an active (in_progress) session."""
    with transaction.atomic():
        session = _get_locked_session(session_id)

        if actor is not None and not (
            actor.is_staff or actor.id in (session.user_id, session.provider_id)
        ):
            raise PermissionDenied("You do not have permission to bill this session.")

        if session.status != Status.IN_PROGRESS:
            raise InvalidStateTransitionError(
                message=f"Cannot bill session in '{session.status}' state. Session must be 'in_progress'.",
                current_status=session.status,
                target_status=Status.IN_PROGRESS,
            )

        Wallet.objects.get_or_create(user=session.user)
        wallet = Wallet.objects.select_for_update().get(user=session.user)

        return _bill_locked_session(session, wallet, now or timezone.now())


def end_session(
    session_id: int,
    actor: User,
    now: datetime | None = None,
) -> tuple[ConsultationSession, BillingResult]:
    """
    End an active session by USER or PROVIDER (in_progress -> completed).

    Any pending completed billable minutes are settled first; if wallet balance runs
    out during settlement, the session records ended_by=system : Insufficient Balance.
    """
    with transaction.atomic():
        session = _get_locked_session(session_id)

        if actor.id == session.user_id:
            actor_role = EndedBy.USER
        elif session.provider_id and actor.id == session.provider_id:
            actor_role = EndedBy.PROVIDER
        else:
            raise PermissionDenied("Only the session user or assigned provider may end this session.")

        validate_transition(session.status, Status.COMPLETED)

        Wallet.objects.get_or_create(user=session.user)
        wallet = Wallet.objects.select_for_update().get(user=session.user)
        current_time = now or timezone.now()

        billing_result = _bill_locked_session(session, wallet, current_time)

        if not billing_result.session_ended:
            session.status = Status.COMPLETED
            session.ended_at = current_time
            session.ended_by = actor_role
            session.end_reason = f"Ended by {actor_role}"
            session.billable_seconds = max(
                0, int((current_time - session.started_at).total_seconds())
            )
            session.save(
                update_fields=[
                    "status",
                    "ended_at",
                    "ended_by",
                    "end_reason",
                    "billable_seconds",
                    "updated_at",
                ]
            )

        return session, billing_result


def cancel_session(session_id: int, actor: User) -> ConsultationSession:
    """Cancel a session before it starts (unassigned/assigned/accepted_by_provider -> cancelled)."""
    with transaction.atomic():
        session = _get_locked_session(session_id)

        if actor.id == session.user_id:
            actor_role = EndedBy.USER
        elif session.provider_id and actor.id == session.provider_id:
            actor_role = EndedBy.PROVIDER
        else:
            raise PermissionDenied(
                "Only the session user or assigned provider may cancel this session."
            )

        validate_transition(session.status, Status.CANCELLED)

        session.status = Status.CANCELLED
        session.ended_at = timezone.now()
        session.ended_by = actor_role
        session.end_reason = f"Cancelled by {actor_role}"
        session.save(
            update_fields=["status", "ended_at", "ended_by", "end_reason", "updated_at"]
        )
        return session


def bill_all_active_sessions(now: datetime | None = None) -> list[BillingResult]:
    """Synchronously run per-minute billing across all currently active sessions."""
    active_ids = list(
        ConsultationSession.objects.filter(status=Status.IN_PROGRESS).values_list("id", flat=True)
    )
    results: list[BillingResult] = []
    for session_id in active_ids:
        try:
            results.append(bill_session(session_id, now=now))
        except InvalidStateTransitionError:
            # Session may have ended concurrently before lock acquisition
            continue
    return results
