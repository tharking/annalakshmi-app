from django.contrib import admin

from .models import (
    OTPChallenge,
    PhoneChangeLog,
    User,
    VolunteerClaimConflict,
    VolunteerClaimEvent,
)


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


@admin.register(VolunteerClaimConflict)
class VolunteerClaimConflictAdmin(admin.ModelAdmin):
    list_display = ["phone", "kind", "status", "user", "created_at"]
    list_filter = ["kind", "status"]
    search_fields = ["phone"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(PhoneChangeLog)
class PhoneChangeLogAdmin(admin.ModelAdmin):
    list_display = ["old_phone", "new_phone", "user", "revoked_action_links",
                    "created_at"]
    search_fields = ["old_phone", "new_phone"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(VolunteerClaimEvent)
class VolunteerClaimEventAdmin(admin.ModelAdmin):
    list_display = ["record_name", "phone", "status", "name_mismatch",
                    "has_sensitive_history", "created_at"]
    list_filter = ["status", "name_mismatch"]
    search_fields = ["phone", "record_name"]
    readonly_fields = ["id", "created_at", "updated_at"]
