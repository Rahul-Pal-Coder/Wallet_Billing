from django.contrib import admin

from billing_sessions.models import ConsultationSession, SessionBillingRecord


@admin.register(ConsultationSession)
class ConsultationSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "provider",
        "status",
        "per_minute_cost",
        "billed_minutes",
        "total_billed",
        "ended_by",
    )
    list_filter = ("status", "ended_by")
    search_fields = ("user__username", "provider__username", "topic")


@admin.register(SessionBillingRecord)
class SessionBillingRecordAdmin(admin.ModelAdmin):
    list_display = ("id", "session", "minute_number", "amount", "billed_at")
