from django.contrib import admin

from .models import Consent, Family, FamilyJoinRequest, FamilyMember


class MemberInline(admin.TabularInline):
    model = FamilyMember
    extra = 0
    fields = ["name", "relationship", "phone", "phone_verified", "is_primary"]


@admin.register(Family)
class FamilyAdmin(admin.ModelAdmin):
    list_display = ["name", "area", "city", "preferred_shelter", "is_demo", "is_active"]
    list_filter = ["is_demo", "is_active", "area"]
    search_fields = ["name", "area", "city"]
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
