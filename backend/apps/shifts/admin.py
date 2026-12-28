from django.contrib import admin

from .models import (
    CookingParty,
    DeliveryRun,
    FeedComment,
    FeedEvent,
    FeedHeart,
    JoinRequest,
    MenuItem,
    Photo,
    ReplacementRequest,
    ServiceRecord,
    ShelterMenuSelection,
    Shift,
    ShiftApplication,
    ShiftOffer,
    SignupInviteLink,
    SignupInviteLinkRedemption,
    VolunteerActionToken,
)


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ["date", "shelter", "status", "meals_needed",
                    "primary_shift", "group_basis"]
    list_filter = ["status", "shelter"]
    date_hierarchy = "date"


@admin.register(ShiftOffer)
class ShiftOfferAdmin(admin.ModelAdmin):
    list_display = ["family", "shift", "status", "offered_at", "responded_at"]
    list_filter = ["status"]



@admin.register(CookingParty)
class CookingPartyAdmin(admin.ModelAdmin):
    list_display = ["title", "host_family", "date", "status",
                    "total_meals", "shift", "capacity_guests"]
    list_filter = ["status"]


@admin.register(JoinRequest)
class JoinRequestAdmin(admin.ModelAdmin):
    list_display = ["family", "party", "status", "guest_count", "created_at"]
    list_filter = ["status"]


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ["name", "category", "is_vegetarian", "serves", "is_active"]
    list_filter = ["category", "is_active"]


@admin.register(DeliveryRun)
class DeliveryRunAdmin(admin.ModelAdmin):
    list_display = ["shift", "family", "status", "meals_delivered", "delivered_at"]
    list_filter = ["status"]


@admin.register(ServiceRecord)
class ServiceRecordAdmin(admin.ModelAdmin):
    list_display = ["service_date", "family", "shelter", "kind", "meals_served", "verified"]
    list_filter = ["kind", "verified", "shelter"]
    date_hierarchy = "service_date"


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = ["caption", "uploaded_by", "consent_confirmed", "created_at"]
    list_filter = ["consent_confirmed"]


@admin.register(ShelterMenuSelection)
class ShelterMenuSelectionAdmin(admin.ModelAdmin):
    list_display = ["shelter", "menu_item", "is_active", "sort_order"]
    list_filter = ["is_active", "shelter"]


@admin.register(ShiftApplication)
class ShiftApplicationAdmin(admin.ModelAdmin):
    list_display = ["family", "shift", "role", "status", "created_at"]
    list_filter = ["status", "role"]


@admin.register(ReplacementRequest)
class ReplacementRequestAdmin(admin.ModelAdmin):
    list_display = ["shift", "requested_by_family", "claimed_by_family",
                    "role", "status"]
    list_filter = ["status", "role"]


@admin.register(VolunteerActionToken)
class VolunteerActionTokenAdmin(admin.ModelAdmin):
    list_display = ["family", "kind", "party", "shift", "expires_at",
                    "revoked_at", "use_count", "last_action"]
    list_filter = ["kind", "expires_at"]
    readonly_fields = ["token_hash"]


@admin.register(SignupInviteLink)
class SignupInviteLinkAdmin(admin.ModelAdmin):
    list_display = ["label", "shift", "role_intent", "is_shared",
                    "expires_at", "uses", "max_uses", "revoked_at",
                    "created_by"]
    list_filter = ["role_intent", "is_shared", "expires_at"]
    readonly_fields = ["token_hash", "uses"]


@admin.register(SignupInviteLinkRedemption)
class SignupInviteLinkRedemptionAdmin(admin.ModelAdmin):
    list_display = ["link", "family", "role", "outcome",
                    "joined_program", "created_at"]
    list_filter = ["outcome"]


@admin.register(FeedEvent)
class FeedEventAdmin(admin.ModelAdmin):
    list_display = ["kind", "headline", "program", "shift",
                    "last_activity_at", "hidden_at"]
    list_filter = ["kind", "program"]
    readonly_fields = ["payload", "dedupe_key", "coalesce_key"]


@admin.register(FeedHeart)
class FeedHeartAdmin(admin.ModelAdmin):
    list_display = ["event", "user", "family", "created_at"]


@admin.register(FeedComment)
class FeedCommentAdmin(admin.ModelAdmin):
    list_display = ["event", "author_user", "author_family",
                    "created_at", "deleted_at"]
