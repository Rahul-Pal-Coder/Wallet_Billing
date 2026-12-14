"""Tests for wallet provisioning, balance checks, and idempotent mock recharge."""

from decimal import Decimal

from django.db import IntegrityError

from tests.base import BaseBillingAPITestCase
from wallet.models import RechargeTransaction, Wallet, WalletTransaction


class WalletAndRechargeTests(BaseBillingAPITestCase):
    def setUp(self):
        self.user = self.create_client_user("wallet_user")
        self.provider = self.create_provider_user("wallet_provider")

    def test_wallet_auto_created_with_zero_balance_for_user_only(self):
        self.client.force_authenticate(user=self.user)
        res = self.client.get("/api/wallet/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Decimal(res.data["balance"]), Decimal("0.00"))

        self.client.force_authenticate(user=self.provider)
        provider_res = self.client.get("/api/wallet/")
        self.assertEqual(provider_res.status_code, 403)

    def test_wallet_balance_cannot_become_negative_at_db_level(self):
        wallet = Wallet.objects.get(user=self.user)
        wallet.balance = Decimal("-1.00")
        with self.assertRaises(IntegrityError):
            wallet.save()

    def test_duplicate_recharge_callback_credits_wallet_only_once(self):
        self.client.force_authenticate(user=self.user)
        init_res = self.client.post(
            "/api/wallet/recharge/initiate/",
            {"amount": "300.00"},
            format="json",
        )
        self.assertEqual(init_res.status_code, 201)
        reference = init_res.data["reference"]
        self.assertEqual(init_res.data["status"], RechargeTransaction.Status.PENDING)

        # First successful webhook callback
        self.client.force_authenticate(user=None)
        cb1 = self.client.post(
            "/api/wallet/recharge/webhook/",
            {"reference": reference, "status": "success"},
            format="json",
        )
        self.assertEqual(cb1.status_code, 200)
        self.assertTrue(cb1.data["wallet_credited"])
        self.assertEqual(Decimal(cb1.data["wallet_balance"]), Decimal("300.00"))

        # Duplicate successful webhook callback for the same reference
        cb2 = self.client.post(
            "/api/wallet/recharge/webhook/",
            {"reference": reference, "status": "success"},
            format="json",
        )
        self.assertEqual(cb2.status_code, 200)
        self.assertFalse(cb2.data["wallet_credited"])
        self.assertEqual(Decimal(cb2.data["wallet_balance"]), Decimal("300.00"))

        wallet = Wallet.objects.get(user=self.user)
        self.assertEqual(wallet.balance, Decimal("300.00"))
        self.assertEqual(
            WalletTransaction.objects.filter(
                wallet=wallet,
                transaction_type=WalletTransaction.TransactionType.CREDIT_RECHARGE,
            ).count(),
            1,
        )

    def test_failed_recharge_does_not_credit_and_cannot_flip_to_success(self):
        self.client.force_authenticate(user=self.user)
        init_res = self.client.post(
            "/api/wallet/recharge/initiate/",
            {"amount": "200.00"},
            format="json",
        )
        reference = init_res.data["reference"]

        self.client.force_authenticate(user=None)
        fail_res = self.client.post(
            "/api/wallet/recharge/webhook/",
            {"reference": reference, "status": "failed"},
            format="json",
        )
        self.assertEqual(fail_res.status_code, 200)
        self.assertFalse(fail_res.data["wallet_credited"])
        self.assertEqual(Decimal(fail_res.data["wallet_balance"]), Decimal("0.00"))

        # Attempting to later mark a failed recharge as success is rejected
        flip_res = self.client.post(
            "/api/wallet/recharge/webhook/",
            {"reference": reference, "status": "success"},
            format="json",
        )
        self.assertEqual(flip_res.status_code, 400)
        self.assertEqual(Wallet.objects.get(user=self.user).balance, Decimal("0.00"))
