"""URL routing for wallet and mock recharge endpoints."""

from django.urls import path

from wallet.views import (
    RechargeInitiateView,
    RechargeListView,
    RechargeWebhookView,
    WalletDetailView,
)

urlpatterns = [
    path("", WalletDetailView.as_view(), name="wallet-detail"),
    path("recharges/", RechargeListView.as_view(), name="recharge-list"),
    path("recharge/initiate/", RechargeInitiateView.as_view(), name="recharge-initiate"),
    path("recharge/webhook/", RechargeWebhookView.as_view(), name="recharge-webhook"),
]
