from django.contrib import admin

from wallet.models import RechargeTransaction, Wallet, WalletTransaction


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "balance", "updated_at")
    search_fields = ("user__username",)


@admin.register(RechargeTransaction)
class RechargeTransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "reference", "amount", "status", "created_at", "completed_at")
    list_filter = ("status",)
    search_fields = ("reference", "user__username")


@admin.register(WalletTransaction)
class WalletTransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "wallet", "transaction_type", "amount", "balance_after", "created_at")
    list_filter = ("transaction_type",)
