"""Shared test helpers and base APITestCase for Wallet Billing tests."""

from decimal import Decimal

from rest_framework.test import APITestCase

from accounts.models import User
from wallet.services import initiate_recharge, process_recharge_webhook


class BaseBillingAPITestCase(APITestCase):
    """Provides convenient user/provider creation and wallet recharge helpers."""

    def create_client_user(self, username: str = "alice", password: str = "StrongPass123!") -> User:
        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password=password,
            role=User.Role.USER,
        )

    def create_provider_user(
        self,
        username: str = "dr_bob",
        password: str = "StrongPass123!",
        per_minute_rate: Decimal = Decimal("50.00"),
    ) -> User:
        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password=password,
            role=User.Role.PROVIDER,
            per_minute_rate=per_minute_rate,
        )

    def recharge_user_wallet(self, user: User, amount: Decimal) -> None:
        tx = initiate_recharge(user=user, amount=amount)
        process_recharge_webhook(reference=tx.reference, incoming_status="success")

    def create_accepted_session(
        self,
        user: User,
        provider: User,
        per_minute_cost: Decimal = Decimal("50.00"),
    ) -> int:
        self.client.force_authenticate(user=user)
        create_res = self.client.post(
            "/api/sessions/",
            {"per_minute_cost": str(per_minute_cost), "topic": "Architecture Review"},
            format="json",
        )
        self.assertEqual(create_res.status_code, 201)
        session_id = create_res.data["id"]

        assign_res = self.client.post(
            f"/api/sessions/{session_id}/assign/",
            {"provider_id": provider.id},
            format="json",
        )
        self.assertEqual(assign_res.status_code, 200)

        self.client.force_authenticate(user=provider)
        accept_res = self.client.post(f"/api/sessions/{session_id}/accept/", format="json")
        self.assertEqual(accept_res.status_code, 200)
        return session_id
