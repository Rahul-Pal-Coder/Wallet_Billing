from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from accounts.models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "per_minute_rate", "is_staff")
    list_filter = ("role", "is_staff", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Consultation Role", {"fields": ("role", "per_minute_rate")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("Consultation Role", {"fields": ("role", "per_minute_rate")}),
    )
