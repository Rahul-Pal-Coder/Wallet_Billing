"""Tests for per-minute billing, insufficient balance auto-end, and idempotent billing."""

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from django.core.management import call_command

from billing_sessions.models import ConsultationSession, SessionBillingRecord
from tests.base import BaseBillingAPITestCase
from wallet.models import Wallet


class BillingAndEdgeCaseTests(BaseBillingAPITestCase):
    def setUp(self):
        self.user = self.create_client_user("billing_user")
        self.provider = self.create_provider_user(
            "billing_provider", per_minute_rate=Decimal("50.00")
        )
        self.t0 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=dt_timezone.utc)

    def test_balance_runs_out_auto_ends_session_without_negative_wallet(self):
        # Start with 290.00 -> cost 50.00/min -> pays minutes 1..5 (250.00), leaving 40.00.
        # At minute 6, wallet has 40.00 < 50.00 -> session ends automatically, wallet stays 40.00.
        self.recharge_user_wallet(self.user, Decimal("290.00"))
        session_id = self.create_accepted_session(
            user=self.user,
            provider=self.provider,
            per_minute_cost=Decimal("50.00"),
        )

        with patch("django.utils.timezone.now", return_value=self.t0):
            self.client.force_authenticate(user=self.user)
            start_res = self.client.post(f"/api/sessions/{session_id}/start/", format="json")
            self.assertEqual(start_res.status_code, 200)

        # Advance 6 minutes and trigger billing
        t_plus_6m = self.t0 + timedelta(minutes=6)
        with patch("django.utils.timezone.now", return_value=t_plus_6m):
            bill_res = self.client.post(f"/api/sessions/{session_id}/bill/", format="json")

        self.assertEqual(bill_res.status_code, 200)
        self.assertTrue(bill_res.data["session_ended"])
        self.assertEqual(bill_res.data["end_reason"], "Insufficient Balance")
        self.assertEqual(bill_res.data["billed_minutes"], 5)
        self.assertEqual(Decimal(bill_res.data["total_billed"]), Decimal("250.00"))
        self.assertEqual(Decimal(bill_res.data["wallet_balance"]), Decimal("40.00"))

        session = ConsultationSession.objects.get(pk=session_id)
        self.assertEqual(session.status, ConsultationSession.Status.COMPLETED)
        self.assertEqual(session.ended_by, ConsultationSession.EndedBy.SYSTEM)
        self.assertEqual(session.end_reason, "Insufficient Balance")
        self.assertEqual(session.ended_summary, "system : Insufficient Balance")
        self.assertEqual(session.billed_minutes, 5)
        self.assertEqual(session.billable_seconds, 360)

        wallet = Wallet.objects.get(user=self.user)
        self.assertEqual(wallet.balance, Decimal("40.00"))
        self.assertGreaterEqual(wallet.balance, Decimal("0.00"))

    def test_duplicate_billing_for_same_minute_does_not_charge_twice(self):
        self.recharge_user_wallet(self.user, Decimal("300.00"))
        session_id = self.create_accepted_session(
            user=self.user,
            provider=self.provider,
            per_minute_cost=Decimal("50.00"),
        )

        with patch("django.utils.timezone.now", return_value=self.t0):
            self.client.force_authenticate(user=self.user)
            self.assertEqual(
                self.client.post(f"/api/sessions/{session_id}/start/", format="json").status_code,
                200,
            )

        # Trigger billing twice at minute 2 (same billable minute window)
        t_plus_2m = self.t0 + timedelta(minutes=2, seconds=10)
        with patch("django.utils.timezone.now", return_value=t_plus_2m):
            first_bill = self.client.post(f"/api/sessions/{session_id}/bill/", format="json")
            second_bill = self.client.post(f"/api/sessions/{session_id}/bill/", format="json")

        self.assertEqual(first_bill.status_code, 200)
        self.assertEqual(first_bill.data["newly_billed_minutes"], 2)
        self.assertEqual(Decimal(first_bill.data["amount_charged"]), Decimal("100.00"))

        self.assertEqual(second_bill.status_code, 200)
        self.assertEqual(second_bill.data["newly_billed_minutes"], 0)
        self.assertEqual(Decimal(second_bill.data["amount_charged"]), Decimal("0.00"))
        self.assertEqual(Decimal(second_bill.data["wallet_balance"]), Decimal("200.00"))

        self.assertEqual(
            SessionBillingRecord.objects.filter(session_id=session_id).count(),
            2,
        )
        self.assertEqual(Wallet.objects.get(user=self.user).balance, Decimal("200.00"))

    def test_per_minute_cost_is_fixed_once_session_starts(self):
        self.recharge_user_wallet(self.user, Decimal("500.00"))
        session_id = self.create_accepted_session(
            user=self.user,
            provider=self.provider,
            per_minute_cost=Decimal("50.00"),
        )

        with patch("django.utils.timezone.now", return_value=self.t0):
            self.client.force_authenticate(user=self.user)
            self.assertEqual(
                self.client.post(f"/api/sessions/{session_id}/start/", format="json").status_code,
                200,
            )

        # Provider changes rate mid-session; active session must keep locked 50.00 rate
        self.provider.per_minute_rate = Decimal("120.00")
        self.provider.save(update_fields=["per_minute_rate"])

        with patch("django.utils.timezone.now", return_value=self.t0 + timedelta(minutes=1)):
            bill_res = self.client.post(f"/api/sessions/{session_id}/bill/", format="json")

        self.assertEqual(bill_res.status_code, 200)
        self.assertEqual(Decimal(bill_res.data["amount_charged"]), Decimal("50.00"))
        self.assertEqual(Decimal(bill_res.data["wallet_balance"]), Decimal("450.00"))

    def test_provider_can_end_active_session_and_management_command_bills_sessions(self):
        self.recharge_user_wallet(self.user, Decimal("500.00"))
        session_id = self.create_accepted_session(
            user=self.user,
            provider=self.provider,
            per_minute_cost=Decimal("50.00"),
        )

        with patch("django.utils.timezone.now", return_value=self.t0):
            self.client.force_authenticate(user=self.user)
            self.client.post(f"/api/sessions/{session_id}/start/", format="json")

        # Run synchronous management command at minute 1
        with patch("django.utils.timezone.now", return_value=self.t0 + timedelta(minutes=1)):
            call_command("bill_active_sessions")

        self.assertEqual(Wallet.objects.get(user=self.user).balance, Decimal("450.00"))

        # Provider ends at minute 3 -> settles remaining 2 minutes (minutes 2 and 3)
        with patch("django.utils.timezone.now", return_value=self.t0 + timedelta(minutes=3)):
            self.client.force_authenticate(user=self.provider)
            end_res = self.client.post(f"/api/sessions/{session_id}/end/", format="json")

        self.assertEqual(end_res.status_code, 200)
        self.assertEqual(end_res.data["status"], ConsultationSession.Status.COMPLETED)
        self.assertEqual(end_res.data["ended_by"], ConsultationSession.EndedBy.PROVIDER)
        self.assertEqual(end_res.data["billed_minutes"], 3)
        self.assertEqual(Decimal(end_res.data["total_billed"]), Decimal("150.00"))
        self.assertEqual(Wallet.objects.get(user=self.user).balance, Decimal("350.00"))
