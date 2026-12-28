from django.contrib import admin

from .models import (
    Consent,
    Family,
    FamilyInvite,
    FamilyJoinRequest,
    FamilyMember,
    OnboardingState,
)


class MemberInline(admin.TabularInline):
    model = FamilyMember
    extra = 0
    fields = ["name", "relationship", "phone", "phone_verified", "is_primary"]


@admin.register(Family)
class FamilyAdmin(admin.ModelAdmin):
    list_display = ["name", "preferred_shelter", "is_demo", "is_active"]
    list_filter = ["is_demo", "is_active"]
    search_fields = ["name"]
    inlines = [MemberInline]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(FamilyMember)
class FamilyMemberAdmin(admin.ModelAdmin):
    list_display = ["name", "family", "relationship", "phone", "phone_verified", "is_primary"]
    list_filter = ["relationship", "phone_verified"]
    search_fields = ["name", "phone", "family__name"]


@admin.register(Consent)
class ConsentAdmin(admin.ModelAdmin):
    list_display = ["member", "kind", "granted", "updated_at"]
    list_filter = ["kind", "granted"]


@admin.register(FamilyJoinRequest)
class FamilyJoinRequestAdmin(admin.ModelAdmin):
    list_display = ["requester_name", "target_family", "status",
                    "decided_via", "created_at"]
    list_filter = ["status", "decided_via"]
    search_fields = ["requester_name", "target_family__name"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(FamilyInvite)
class FamilyInviteAdmin(admin.ModelAdmin):
    list_display = ["family", "program", "invited_name", "expires_at",
                    "redeemed_at", "revoked_at"]
    readonly_fields = ["id", "token_hash", "created_at", "updated_at"]


@admin.register(OnboardingState)
class OnboardingStateAdmin(admin.ModelAdmin):
    list_display = ["user", "family_mode", "source", "completed_at"]
    list_filter = ["family_mode", "source"]
    readonly_fields = ["id", "created_at", "updated_at"]
