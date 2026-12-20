from django.contrib import admin

from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    MenuItem,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
    WaitlistEntry,
)


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ["date", "shelter", "status", "meals_needed"]
    list_filter = ["status", "shelter"]
    date_hierarchy = "date"


@admin.register(ShiftOffer)
class ShiftOfferAdmin(admin.ModelAdmin):
    list_display = ["family", "shift", "status", "offered_at", "responded_at"]
    list_filter = ["status"]


@admin.register(WaitlistEntry)
class WaitlistAdmin(admin.ModelAdmin):
    list_display = ["family", "shelter", "status", "source", "created_at"]
    list_filter = ["status", "source"]


@admin.register(CookingParty)
class CookingPartyAdmin(admin.ModelAdmin):
    list_display = ["title", "host_family", "date", "status", "capacity_guests"]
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
