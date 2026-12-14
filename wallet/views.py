"""Views for wallet inspection and mock recharge lifecycle."""

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsClientUser
from wallet.models import RechargeTransaction, Wallet
from wallet.serializers import (
    RechargeInitiateSerializer,
    RechargeTransactionSerializer,
    RechargeWebhookSerializer,
    WalletSerializer,
)
from wallet.services import (
    get_or_create_wallet,
    initiate_recharge,
    process_recharge_webhook,
)


class WalletDetailView(APIView):
    """View the authenticated USER's current wallet balance and ledger history."""

    permission_classes = [IsClientUser]

    def get(self, request):
        wallet = get_or_create_wallet(request.user)
        return Response(WalletSerializer(wallet).data)


class RechargeListView(generics.ListAPIView):
    """List mock recharge transactions for the authenticated USER."""

    permission_classes = [IsClientUser]
    serializer_class = RechargeTransactionSerializer

    def get_queryset(self):
        return RechargeTransaction.objects.filter(user=self.request.user)


class RechargeInitiateView(APIView):
    """Initiate a pending mock wallet recharge."""

    permission_classes = [IsClientUser]

    def post(self, request):
        serializer = RechargeInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tx = initiate_recharge(
            user=request.user,
            amount=serializer.validated_data["amount"],
            reference=serializer.validated_data.get("reference"),
        )
        return Response(RechargeTransactionSerializer(tx).data, status=status.HTTP_201_CREATED)


class RechargeWebhookView(APIView):
    """
    Mock payment gateway callback/webhook.

    Idempotent: repeated 'success' callbacks for the same reference will return
    200 OK without crediting the wallet more than once.
    """

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = RechargeWebhookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tx, credited = process_recharge_webhook(
            reference=serializer.validated_data["reference"],
            incoming_status=serializer.validated_data["status"],
        )
        wallet = Wallet.objects.get(user=tx.user)
        return Response(
            {
                "transaction": RechargeTransactionSerializer(tx).data,
                "wallet_credited": credited,
                "wallet_balance": str(wallet.balance),
            },
            status=status.HTTP_200_OK,
        )
