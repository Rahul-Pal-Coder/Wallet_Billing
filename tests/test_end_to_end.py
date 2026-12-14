"""End-to-end happy path test covering registration, JWT auth, recharge, session & billing."""

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from rest_framework.test import APITestCase

from billing_sessions.models import ConsultationSession
from wallet.models import Wallet


class EndToEndHappyPathTests(APITestCase):
    def test_happy_path_full_consultation_flow(self):
        # 1. Register USER and PROVIDER via API
        user_reg = self.client.post(
            "/api/auth/register/",
            {
                "username": "e2e_client",
                "email": "client@example.com",
                "password": "Password123!",
                "role": "USER",
            },
            format="json",
        )
        self.assertEqual(user_reg.status_code, 201)
        user_token = user_reg.data["tokens"]["access"]
        user_id = user_reg.data["user"]["id"]

        prov_reg = self.client.post(
            "/api/auth/register/",
            {
                "username": "e2e_provider",
                "email": "provider@example.com",
                "password": "Password123!",
                "role": "PROVIDER",
                "per_minute_rate": "50.00",
            },
            format="json",
        )
        self.assertEqual(prov_reg.status_code, 201)
        provider_token = prov_reg.data["tokens"]["access"]
        provider_id = prov_reg.data["user"]["id"]

        # 2. Recharge wallet (initiate -> webhook success)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
        init_res = self.client.post(
            "/api/wallet/recharge/initiate/",
            {"amount": "500.00"},
            format="json",
        )
        self.assertEqual(init_res.status_code, 201)
        reference = init_res.data["reference"]

        self.client.credentials()
        webhook_res = self.client.post(
            "/api/wallet/recharge/webhook/",
            {"reference": reference, "status": "success"},
            format="json",
        )
        self.assertEqual(webhook_res.status_code, 200)
        self.assertEqual(Decimal(webhook_res.data["wallet_balance"]), Decimal("500.00"))

        # 3. Create session (unassigned) -> Assign provider -> Provider accepts
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
        create_res = self.client.post(
            "/api/sessions/",
            {"per_minute_cost": "50.00", "topic": "System Design"},
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        self.assertEqual(create_res.data["status"], ConsultationSession.Status.UNASSIGNED)
        session_id = create_res.data["id"]

        assign_res = self.client.post(
            f"/api/sessions/{session_id}/assign/",
            {"provider_id": provider_id},
            format="json",
        )
        self.assertEqual(assign_res.status_code, 200)
        self.assertEqual(assign_res.data["status"], ConsultationSession.Status.ASSIGNED)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {provider_token}")
        accept_res = self.client.post(f"/api/sessions/{session_id}/accept/", format="json")
        self.assertEqual(accept_res.status_code, 200)
        self.assertEqual(
            accept_res.data["status"], ConsultationSession.Status.ACCEPTED_BY_PROVIDER
        )

        # 4. Start session -> Bill for 2 minutes -> End session
        t0 = datetime.now(dt_timezone.utc)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
        with patch("django.utils.timezone.now", return_value=t0):
            start_res = self.client.post(f"/api/sessions/{session_id}/start/", format="json")
        self.assertEqual(start_res.status_code, 200)
        self.assertEqual(start_res.data["status"], ConsultationSession.Status.IN_PROGRESS)

        t_plus_2m = t0 + timedelta(minutes=2)
        with patch("django.utils.timezone.now", return_value=t_plus_2m):
            bill_res = self.client.post(f"/api/sessions/{session_id}/bill/", format="json")
            self.assertEqual(bill_res.status_code, 200)
            self.assertEqual(bill_res.data["newly_billed_minutes"], 2)
            self.assertEqual(Decimal(bill_res.data["amount_charged"]), Decimal("100.00"))

            end_res = self.client.post(f"/api/sessions/{session_id}/end/", format="json")

        self.assertEqual(end_res.status_code, 200)
        self.assertEqual(end_res.data["status"], ConsultationSession.Status.COMPLETED)
        self.assertEqual(end_res.data["ended_by"], ConsultationSession.EndedBy.USER)
        self.assertEqual(end_res.data["billed_minutes"], 2)
        self.assertEqual(Decimal(end_res.data["total_billed"]), Decimal("100.00"))

        wallet = Wallet.objects.get(user_id=user_id)
        self.assertEqual(wallet.balance, Decimal("400.00"))
