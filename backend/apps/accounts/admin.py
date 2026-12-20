from django.contrib import admin

from .models import OTPChallenge, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ["phone", "name", "is_staff", "phone_verified_at", "created_at"]
    list_filter = ["is_staff", "is_active"]
    search_fields = ["phone", "name"]
    readonly_fields = ["id", "created_at", "updated_at", "last_login"]


@admin.register(OTPChallenge)
class OTPChallengeAdmin(admin.ModelAdmin):
    list_display = ["phone", "purpose", "expires_at", "attempts", "consumed_at"]
    list_filter = ["purpose"]
    search_fields = ["phone"]
    readonly_fields = ["id", "code_hash", "created_at", "updated_at"]
