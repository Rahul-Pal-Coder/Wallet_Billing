"""Tests for consultation session state machine, transitions, and role permissions."""

from decimal import Decimal

from billing_sessions.models import ConsultationSession
from tests.base import BaseBillingAPITestCase


class SessionStateMachineTests(BaseBillingAPITestCase):
    def setUp(self):
        self.user = self.create_client_user("state_user")
        self.other_user = self.create_client_user("other_user")
        self.provider = self.create_provider_user("state_provider")
        self.other_provider = self.create_provider_user("other_provider")

    def test_insufficient_balance_cannot_start_session(self):
        # Cost = 50/min -> minimum required to start = 5 * 50 = 250.00
        self.recharge_user_wallet(self.user, Decimal("249.99"))
        session_id = self.create_accepted_session(
            user=self.user,
            provider=self.provider,
            per_minute_cost=Decimal("50.00"),
        )

        self.client.force_authenticate(user=self.user)
        start_res = self.client.post(f"/api/sessions/{session_id}/start/", format="json")
        self.assertEqual(start_res.status_code, 400)

        session = ConsultationSession.objects.get(pk=session_id)
        self.assertEqual(session.status, ConsultationSession.Status.ACCEPTED_BY_PROVIDER)
        self.assertIsNone(session.started_at)

    def test_invalid_state_transitions_return_400(self):
        self.recharge_user_wallet(self.user, Decimal("500.00"))
        self.client.force_authenticate(user=self.user)

        create_res = self.client.post(
            "/api/sessions/",
            {"per_minute_cost": "50.00"},
            format="json",
        )
        session_id = create_res.data["id"]

        # Ending a session before it has started -> 400
        end_unassigned = self.client.post(f"/api/sessions/{session_id}/end/", format="json")
        self.assertEqual(end_unassigned.status_code, 400)

        # Starting an unassigned session -> 400
        start_unassigned = self.client.post(f"/api/sessions/{session_id}/start/", format="json")
        self.assertEqual(start_unassigned.status_code, 400)

        # Billing an unassigned session -> 400
        bill_unassigned = self.client.post(f"/api/sessions/{session_id}/bill/", format="json")
        self.assertEqual(bill_unassigned.status_code, 400)

        # Provider accepting an unassigned session -> 403/400 (not assigned to them yet)
        # Assign first, then test starting before accept -> 400
        assign_res = self.client.post(
            f"/api/sessions/{session_id}/assign/",
            {"provider_id": self.provider.id},
            format="json",
        )
        self.assertEqual(assign_res.status_code, 200)

        start_before_accept = self.client.post(
            f"/api/sessions/{session_id}/start/", format="json"
        )
        self.assertEqual(start_before_accept.status_code, 400)

        # End after assign (before start) -> 400
        end_before_start = self.client.post(f"/api/sessions/{session_id}/end/", format="json")
        self.assertEqual(end_before_start.status_code, 400)

        # Accept -> Start -> Cancel (cannot cancel in_progress -> 400)
        self.client.force_authenticate(user=self.provider)
        self.assertEqual(
            self.client.post(f"/api/sessions/{session_id}/accept/", format="json").status_code,
            200,
        )
        self.client.force_authenticate(user=self.user)
        self.assertEqual(
            self.client.post(f"/api/sessions/{session_id}/start/", format="json").status_code,
            200,
        )
        cancel_active = self.client.post(f"/api/sessions/{session_id}/cancel/", format="json")
        self.assertEqual(cancel_active.status_code, 400)

    def test_user_cannot_have_two_active_sessions_simultaneously(self):
        self.recharge_user_wallet(self.user, Decimal("1000.00"))
        s1 = self.create_accepted_session(self.user, self.provider, Decimal("50.00"))
        s2 = self.create_accepted_session(self.user, self.other_provider, Decimal("50.00"))

        self.client.force_authenticate(user=self.user)
        self.assertEqual(
            self.client.post(f"/api/sessions/{s1}/start/", format="json").status_code,
            200,
        )
        second_start = self.client.post(f"/api/sessions/{s2}/start/", format="json")
        self.assertEqual(second_start.status_code, 400)

        self.assertEqual(
            ConsultationSession.objects.filter(
                user=self.user, status=ConsultationSession.Status.IN_PROGRESS
            ).count(),
            1,
        )

    def test_role_enforcement_on_session_actions(self):
        # Provider cannot create a consultation session
        self.client.force_authenticate(user=self.provider)
        res = self.client.post("/api/sessions/", {"per_minute_cost": "50.00"}, format="json")
        self.assertEqual(res.status_code, 403)

        # User creates and assigns to self.provider
        self.client.force_authenticate(user=self.user)
        session_id = self.client.post(
            "/api/sessions/", {"per_minute_cost": "50.00"}, format="json"
        ).data["id"]
        self.client.post(
            f"/api/sessions/{session_id}/assign/",
            {"provider_id": self.provider.id},
            format="json",
        )

        # Client user cannot accept a session
        self.assertEqual(
            self.client.post(f"/api/sessions/{session_id}/accept/", format="json").status_code,
            403,
        )

        # Unassigned other_provider cannot accept the session
        self.client.force_authenticate(user=self.other_provider)
        self.assertEqual(
            self.client.post(f"/api/sessions/{session_id}/accept/", format="json").status_code,
            403,
        )

    def test_cancel_before_start(self):
        session_id = self.create_accepted_session(self.user, self.provider, Decimal("50.00"))
        self.client.force_authenticate(user=self.user)
        res = self.client.post(f"/api/sessions/{session_id}/cancel/", format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["status"], ConsultationSession.Status.CANCELLED)
        self.assertEqual(res.data["ended_by"], ConsultationSession.EndedBy.USER)
