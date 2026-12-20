from django.contrib import admin

from .models import Consent, Family, FamilyMember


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
