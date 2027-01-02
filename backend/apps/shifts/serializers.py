from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator
from apps.families.serializers import PublicFamilySerializer
from apps.shelters.serializers import PublicShelterSerializer

from .fairness import fairness_from_context
from .models import (
    DeliveryRun,
    MenuItem,
    Photo,
    ReplacementRequest,
    ServiceRecord,
    ShelterMenuSelection,
    Shift,
    ShiftApplication,
    ShiftOffer,
)


class MenuItemSerializer(serializers.ModelSerializer):
    # No auto unique validator: duplicates handled in view (409).
    name = serializers.CharField(max_length=160, validators=[])
    # Required on create (no silent default 50); partial edits omit it.
    serves = serializers.IntegerField(required=True)

    class Meta:
        model = MenuItem
        fields = "__all__"
        read_only_fields = ["id", "program", "created_at", "updated_at"]
        # Duplicate names handled in MenuListView (409 + existing item).
        validators = []

    def validate_name(self, value):
        name = " ".join((value or "").split())
        if len(name) < 2:
            raise serializers.ValidationError(
                "Give the menu item a name (at least 2 characters).")
        return name

    def validate_description(self, value):
        return (value or "").strip()

    def validate(self, attrs):
        # Serves is required when adding an item: no silent 50.
        if self.instance is None and not attrs.get("serves"):
            raise serializers.ValidationError(
                {"serves": "How many meals does one batch serve? "
                           "This is required."})
        return attrs

    def validate_serves(self, value):
        if not value or value < 1 or value > 1000:
            raise serializers.ValidationError(
                "Serves per batch must be between 1 and 1000.")
        return value

    def validate_prep_time_minutes(self, value):
        if value is not None and value > 1440:
            raise serializers.ValidationError(
                "Prep time must be 1440 minutes or less.")
        return value


class ShiftSerializer(serializers.ModelSerializer):
    """One Signup entity. Grouped Signups serialize from the primary:
    linked_shifts lists each linked shelter with its own meals,
    total_meals is the combined cook, and menu/pics/host/post fields
    come from the primary even when a linked shift is fetched."""
    shelter = PublicShelterSerializer(read_only=True)
    shelter_id = serializers.UUIDField(write_only=True, required=False)
    assigned_family = serializers.SerializerMethodField()
    cook_family = serializers.SerializerMethodField()
    delivery_family = serializers.SerializerMethodField()
    primary_shift_id = serializers.SerializerMethodField()
    is_primary = serializers.SerializerMethodField()
    is_linked = serializers.SerializerMethodField()
    linked_shifts = serializers.SerializerMethodField()
    total_meals = serializers.SerializerMethodField()
    group = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    lifecycle_stage = serializers.ReadOnlyField()
    lifecycle_label = serializers.ReadOnlyField()
    host_attendees = serializers.SerializerMethodField()
    host_meal = serializers.SerializerMethodField()
    host_meals_count = serializers.SerializerMethodField()
    host_submitted_at = serializers.SerializerMethodField()
    posted_at = serializers.SerializerMethodField()
    photo_count = serializers.SerializerMethodField()
    consented_photo_count = serializers.SerializerMethodField()
    post_caption = serializers.SerializerMethodField()
    menu_items_detail = serializers.SerializerMethodField()
    menu_names = serializers.SerializerMethodField()
    menu_text = serializers.SerializerMethodField()
    row_status = serializers.SerializerMethodField()
    supplies_checklist = serializers.SerializerMethodField()
    delivery_details = serializers.SerializerMethodField()
    contributors = serializers.SerializerMethodField()
    contributor_count = serializers.SerializerMethodField()
    contributor_family_ids = serializers.SerializerMethodField()
    menu_mode = serializers.SerializerMethodField()
    supply_claims = serializers.SerializerMethodField()
    payment_handles = serializers.SerializerMethodField()
    contribute_cta = serializers.SerializerMethodField()
    is_team_member = serializers.SerializerMethodField()
    photo_thumbnails = serializers.SerializerMethodField()
    cancel_reason = serializers.SerializerMethodField()
    cancelled_at = serializers.SerializerMethodField()
    cancel_reason_label = serializers.SerializerMethodField()
    past_unfilled = serializers.SerializerMethodField()
    open_role_intent = serializers.SerializerMethodField()
    addable_shelters = serializers.SerializerMethodField()
    viewer_cancelled_invite = serializers.SerializerMethodField()
    completion_source = serializers.SerializerMethodField()
    completion_at = serializers.SerializerMethodField()
    completion_label = serializers.SerializerMethodField()
    cancellation_source = serializers.SerializerMethodField()
    cancellation_label = serializers.SerializerMethodField()
    thank_you_no_pics = serializers.SerializerMethodField()
    next_action = serializers.SerializerMethodField()
    replacement = serializers.SerializerMethodField()
    action_items = serializers.SerializerMethodField()
    pending_invite_count = serializers.SerializerMethodField()
    host_plan = serializers.SerializerMethodField()
    is_test_family = serializers.SerializerMethodField()
    host_is_test_family = serializers.SerializerMethodField()

    class Meta:
        model = Shift
        fields = ["id", "shelter", "shelter_id", "date", "start_time",
                  "meals_needed", "total_meals",
                  "status", "lifecycle_stage", "lifecycle_label",
                  "host_attendees", "host_meal", "host_meals_count",
                  "host_submitted_at", "posted_at", "photo_count",
                  "consented_photo_count",
                  "post_caption",
                  "menu_mode", "menu_items", "menu_items_detail", "menu_names",
                  "menu_text", "row_status",
                  "supplies_checklist", "supply_claims", "supply_list",
                  "payment_handles", "contribute_cta", "is_team_member",
                  "notes",
                  "assigned_family", "cook_family", "delivery_family",
                  "primary_shift_id", "is_primary",
                  "is_linked", "linked_shifts", "group_basis", "group",
                  "delivery_details",
                  "contributors", "contributor_count",
                  "contributor_family_ids",
                  "photo_thumbnails", "cancel_reason",
                  "cancelled_at", "cancel_reason_label",
                  "past_unfilled", "open_role_intent",
                  "addable_shelters", "viewer_cancelled_invite",
                  "completion_source", "completion_at",
                  "completion_label", "cancellation_source",
                  "cancellation_label", "thank_you_no_pics",
                  "next_action", "replacement", "action_items",
                  "pending_invite_count", "host_plan",
                  "contributors_open", "contributor_cap",
                  "delivery_help_needed", "delivery_open",
                  "is_test_family", "host_is_test_family",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "status", "group_basis",
                            "host_attendees", "host_meal",
                            "host_meals_count", "host_submitted_at",
                            "posted_at", "created_at", "updated_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Menu lives on the primary, and shows only when the host
        # chose menu_mode=in_app (Phase 3).
        primary = self._primary(instance)
        data["menu_items"] = (
            [str(m.id) for m in primary.menu_items.all()]
            if primary.menu_mode == "in_app" else [])
        return data

    def _request_user(self):
        # History payloads pass the viewer directly (no request).
        if self.context.get("user") is not None:
            return self.context["user"]
        request = self.context.get("request")
        return getattr(request, "user", None)

    def _show_test(self):
        cached = getattr(self, "_show_test_cache", None)
        if cached is None:
            if "show_test" in self.context:
                cached = bool(self.context["show_test"])
            else:
                from apps.core.test_families import show_test_data

                cached = show_test_data(
                    self.context.get("request")
                    or self._request_user())
            self._show_test_cache = cached
        return cached

    def _viewer_family_id(self):
        cached = getattr(self, "_viewer_family_id_cache", "unset")
        if cached == "unset":
            user = self._request_user()
            fam = get_user_family(user) if user else None
            cached = fam.id if fam else None
            self._viewer_family_id_cache = cached
        return cached

    def _scrubbed(self, family):
        """Test family this viewer may not see (own never scrubbed)."""
        return bool(family is not None and family.is_demo
                    and not self._show_test()
                    and family.id != self._viewer_family_id())

    def get_is_test_family(self, obj) -> bool:
        # Badge data only when debug is ON (#245); OFF viewers learn
        # nothing about which families are test.
        if not self._show_test():
            return False
        from apps.core.test_families import signup_team_families

        return any(f.is_demo
                   for f in signup_team_families(self._primary(obj)))

    def get_host_is_test_family(self, obj) -> bool:
        if not self._show_test():
            return False
        from .services import slot_family

        host = slot_family(self._primary(obj), "cook")
        return bool(host is not None and host.is_demo)

    def get_menu_mode(self, obj) -> str:
        return self._primary(obj).menu_mode

    def get_supply_claims(self, obj) -> list:
        primary = self._primary(obj)
        if primary.menu_mode != "in_app" and not primary.supply_list:
            return []
        from .services import supply_claim_rows

        rows = supply_claim_rows(primary)
        if not self._show_test():
            rows = [r for r in rows
                    if not r.pop("_family_is_demo", False)
                    or r["family_id"] == str(self._viewer_family_id())]
        else:
            for r in rows:
                r.pop("_family_is_demo", None)
        return rows

    def get_payment_handles(self, obj) -> dict | None:
        """Host Zelle/Venmo/PayPal: Signup team + organizers only."""
        from .services import payment_handles_payload, slot_family

        host = slot_family(self._primary(obj), "cook")
        if self._scrubbed(host):
            return None
        return payment_handles_payload(self._request_user(), obj)

    def get_contribute_cta(self, obj) -> dict | None:
        """Non-team: contribute supplies/pay CTA, no handles."""
        from .services import contribute_cta_payload

        return contribute_cta_payload(self._request_user(), obj)

    def get_is_team_member(self, obj) -> bool:
        from .services import is_team_member

        return is_team_member(self._request_user(), obj)

    # -- primary/group resolution, cached per serializer instance --
    def _grouped(self, obj):
        cache = getattr(self, "_grouped_cache", None)
        if cache is None:
            cache = self._grouped_cache = {}
        primary_id = obj.primary_shift_id or obj.pk
        if primary_id not in cache:
            from .services import grouped_shifts

            cache[primary_id] = grouped_shifts(obj)
        return cache[primary_id]

    def _primary(self, obj):
        return self._grouped(obj)[0]

    def _slot(self, obj, slot):
        cache = getattr(self, "_slot_cache", None)
        if cache is None:
            cache = self._slot_cache = {}
        key = (obj.pk, slot)
        if key not in cache:
            result = None
            for offer in obj.offers.all():
                if offer.status in ("accepted", "completed") and (
                        offer.role == "cook_delivery" or offer.role == slot):
                    if self._scrubbed(offer.family):
                        # Row stays, role stays taken/open-accurate,
                        # test name omitted (#245).
                        result = {
                            "id": None,
                            "name": ("Host taken" if slot == "cook"
                                     else "Delivery taken"),
                            "member_count": 0, "avatar_url": None,
                            "is_test_family": False}
                    else:
                        result = PublicFamilySerializer(
                            offer.family).data
                    break
            cache[key] = result
        return cache[key]

    def get_assigned_family(self, obj) -> dict | None:
        return self._slot(obj, "cook")

    def get_cook_family(self, obj) -> dict | None:
        return self._slot(obj, "cook")

    def get_delivery_family(self, obj) -> dict | None:
        return self._slot(obj, "delivery")

    def get_status(self, obj) -> str:
        return self._primary(obj).status

    def get_cancel_reason(self, obj) -> str:
        return self._primary(obj).cancel_reason or ""

    def get_cancelled_at(self, obj) -> str | None:
        primary = self._primary(obj)
        return (primary.cancelled_at.isoformat()
                if primary.cancelled_at else None)

    def get_cancel_reason_label(self, obj) -> str:
        primary = self._primary(obj)
        if not primary.cancel_reason:
            return ""
        return Shift.CancelReason(primary.cancel_reason).label

    def get_past_unfilled(self, obj) -> dict | None:
        """Grace-week label/actions data, organizers of this
        shelter only. Volunteers never see needing-help copy for
        a past Signup."""
        primary = self._primary(obj)
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return None
        from apps.programs.permissions import can_coordinate_shelter

        if not can_coordinate_shelter(user, primary.shelter):
            return None
        from .services import past_unfilled_info

        return past_unfilled_info(primary)

    def get_open_role_intent(self, obj) -> str | None:
        from .services import open_role_intent

        return open_role_intent(self._primary(obj))[0]

    def get_addable_shelters(self, obj) -> list:
        primary = self._primary(obj)
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return []
        from .services import addable_shelters, slot_family
        fam = get_user_family(user)
        cook = slot_family(primary, "cook")
        is_host = bool(fam and cook and fam.id == cook.id)
        if not is_host and not is_coordinator(
                user, program=primary.shelter.program):
            return []
        return addable_shelters(primary)

    def get_viewer_cancelled_invite(self, obj) -> dict | None:
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return None
        fam = get_user_family(user)
        if fam is None:
            return None
        from .models import ShiftOffer
        from .services import RELINK_CANCEL_REASON
        offer = (ShiftOffer.objects.filter(
            shift__in=self._grouped(obj), family=fam,
            status=ShiftOffer.Status.CANCELLED,
            decline_reason=RELINK_CANCEL_REASON)
            .select_related("shift__shelter")
            .order_by("-responded_at").first())
        if offer is None:
            return None
        # If viewer later joined grouped Signup, not cancelled view.
        if ShiftOffer.objects.filter(
                shift__in=self._grouped(obj), family=fam,
                status__in=[ShiftOffer.Status.OFFERED,
                            ShiftOffer.Status.ACCEPTED]).exists():
            return None
        return {
            "offer_id": str(offer.id),
            "status": "cancelled",
            "reason": RELINK_CANCEL_REASON,
            "shelter_name": offer.shift.shelter.name,
            "message": (
                "Signup cancelled. This invite was cancelled because "
                f"{offer.shift.shelter.name} was added to another "
                "family's grouped Signup for the same date."),
        }

    def get_primary_shift_id(self, obj) -> str | None:
        return str(obj.primary_shift_id) if obj.is_linked else None

    def get_is_primary(self, obj) -> bool:
        return obj.is_primary

    def get_is_linked(self, obj) -> bool:
        return obj.is_linked

    def _shelter_entry(self, primary, grouped_shift) -> dict:
        from .services import shelter_group_basis

        _basis, miles = shelter_group_basis(
            primary.shelter, grouped_shift.shelter)
        return {
            "shift_id": str(grouped_shift.id),
            "shelter_id": str(grouped_shift.shelter_id),
            "name": grouped_shift.shelter.name,
            "address": grouped_shift.shelter.address,
            "notes": (grouped_shift.shelter.notes
                      if getattr(getattr(self.context.get("request"),
                                         "user", None),
                                 "is_authenticated", False) else ""),
            "city": grouped_shift.shelter.city,
            "area": grouped_shift.shelter.area,
            "meals_needed": grouped_shift.meals_needed,
            "is_primary": grouped_shift.pk == primary.pk,
            "basis": grouped_shift.group_basis,
            "distance_miles": (round(miles, 1)
                               if miles is not None else None),
        }

    def get_linked_shifts(self, obj) -> list:
        grouped = self._grouped(obj)
        return [self._shelter_entry(grouped[0], g) for g in grouped[1:]]

    def get_total_meals(self, obj) -> int:
        return sum(g.meals_needed for g in self._grouped(obj))


    def get_delivery_details(self, obj) -> dict | None:
        """Pickup + drop-off for the delivery family (and host /
        organizer): pickup address/time, host contact (visible to
        the Signup team by default unless that member turned on
        hide_phone), and each shelter's drop-off details.
        Nobody else sees any of this."""
        primary = self._primary(obj)
        grouped = self._grouped(obj)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None
        fam = get_user_family(user)
        from .services import slot_family
        cook = slot_family(primary, "cook")
        delivery = slot_family(primary, "delivery")
        from .services import contributor_families
        allowed = bool(
            is_coordinator(user, program=primary.shelter.program)
            or (fam and cook and fam.id == cook.id)
            or (fam and delivery and fam.id == delivery.id)
            or (fam and fam.id in {f.id for f in
                                   contributor_families(primary)}))
        if not allowed or (cook is None and delivery is None):
            return None
        party = self._group_party(obj)
        cook_scrubbed = self._scrubbed(cook)
        pickup_address = ("" if cook_scrubbed else
                          (primary.pickup_place
                           or (primary.cooking_location_text
                               if primary.cooking_location_type == "other"
                               else "")
                           or (party.address if party and party.address
                               else (cook.home_address if cook else ""))))
        host_contact = None
        if cook is not None and not cook_scrubbed:
            member = cook.members.exclude(phone="").exclude(
                consents__kind="hide_phone",
                consents__granted=True).order_by(
                "-is_primary", "name").first()
            if member is not None:
                host_contact = {"name": member.name,
                                "phone": member.phone}
        return {
            "pickup": {
                "label": "Host family's place",
                "host_family": ("Host taken" if cook_scrubbed
                                else cook.name if cook else None),
                "host_family_id": (None if cook_scrubbed
                                   else str(cook.id) if cook else None),
                "address": pickup_address or None,
                "time": ((primary.pickup_time or primary.start_time)
                         .isoformat()
                         if (primary.pickup_time or primary.start_time)
                         else None),
                "note": primary.pickup_note or "",
                "cooking_location_type":
                    primary.cooking_location_type,
                "handed_over": primary.handed_over_at is not None,
                "host_contact": host_contact,
            },
            "dropoffs": [{
                "shelter_id": str(g.shelter_id),
                "name": g.shelter.name,
                "address": g.shelter.address,
                # Ring 2 drop-off instructions; "notes" key kept
                # for older clients, now carrying Ring 2 text only
                # inside this team-only payload.
                "notes": g.shelter.dropoff_instructions or "",
                "dropoff_instructions":
                    g.shelter.dropoff_instructions or "",
                "city": g.shelter.city,
                "area": g.shelter.area,
                "contact_name": g.shelter.contact_name,
                "contact_phone": g.shelter.contact_phone,
                "meals_needed": g.meals_needed,
            } for g in grouped],
            "total_meals": sum(g.meals_needed for g in grouped),
        }

    def get_menu_text(self, obj) -> str:
        """Host-typed menu (Ring 1); blank = arranging outside
        the app. Lives on the primary Signup."""
        return self._primary(obj).menu_text or ""

    def get_menu_names(self, obj) -> list:
        # Simplify: menu_text wins when set, so cards/captions
        # reading menu_names keep working with the text box.
        primary = self._primary(obj)
        if (primary.menu_text or "").strip():
            return [primary.menu_text]
        if primary.menu_mode != "in_app":
            return []
        return [m.name for m in primary.menu_items.all()]

    def get_row_status(self, obj) -> dict:
        """Per-area status for the standard detail rows."""
        from .services import signup_row_status

        primary = self._primary(obj)
        return signup_row_status(
            primary, viewer_family=self._viewer_family(),
            is_organizer=self._viewer_is_organizer(primary),
            show_test=self._show_test())

    def get_supplies_checklist(self, obj) -> list:
        from .services import supplies_checklist

        return supplies_checklist(self._primary(obj))

    def get_menu_items_detail(self, obj) -> list:
        primary = self._primary(obj)
        if primary.menu_mode != "in_app":
            return []
        return MenuItemSerializer(primary.menu_items.all(), many=True).data

    def get_pending_invite_count(self, obj) -> int:
        """Ring 1: how many invites are pending, never who
        (3-ring privacy, Kamal Dec 31 2026)."""
        from .services import pending_invite_count

        return pending_invite_count(
            self._primary(obj), include_test=self._show_test())

    def get_host_plan(self, obj) -> dict:
        from .host_workspace import host_plan_payload

        return host_plan_payload(self._request_user(), obj)

    def get_host_attendees(self, obj) -> str:
        """Ring 2 (Signup team + organizers) only: attendee text
        can name children, so browsing volunteers never see it."""
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return ""
        primary = self._primary(obj)
        from .services import is_team_member, slot_family

        if self._scrubbed(slot_family(primary, "cook")):
            return ""
        if is_team_member(user, primary) or is_coordinator(
                user, program=primary.shelter.program):
            return primary.host_attendees
        return ""

    def get_host_meal(self, obj) -> str:
        return self._primary(obj).host_meal

    def get_host_meals_count(self, obj) -> int | None:
        return self._primary(obj).host_meals_count

    def get_host_submitted_at(self, obj):
        return self._primary(obj).host_submitted_at

    def get_posted_at(self, obj):
        return self._primary(obj).posted_at

    def get_completion_source(self, obj) -> str:
        return self._primary(obj).completion_source

    def get_completion_at(self, obj):
        return self._primary(obj).completion_at

    def get_completion_label(self, obj) -> str | None:
        return obj.completion_label

    def get_cancellation_source(self, obj) -> str:
        return self._primary(obj).cancellation_source

    def get_cancellation_label(self, obj) -> str | None:
        return obj.cancellation_label

    def get_thank_you_no_pics(self, obj) -> bool:
        primary = self._primary(obj)
        return (primary.lifecycle_stage == "ready_for_post"
                and not primary.photos.filter(
                    consent_confirmed=True).exists())


    def _viewer_family(self):
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return None
        cache = getattr(self, "_viewer_family_cache", None)
        if cache is None:
            cache = self._viewer_family_cache = {}
        if user.pk not in cache:
            cache[user.pk] = get_user_family(user)
        return cache[user.pk]

    def _viewer_is_organizer(self, primary):
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return False
        cache = getattr(self, "_organizer_cache", None)
        if cache is None:
            cache = self._organizer_cache = {}
        program_id = primary.shelter.program_id
        if program_id not in cache:
            from apps.programs.permissions import (
                can_coordinate_program,
            )

            cache[program_id] = can_coordinate_program(
                user, primary.shelter.program)
        return cache[program_id]

    def get_replacement(self, obj) -> dict | None:
        """Substitute summary, Ring 2/3 only (services scopes)."""
        from .services import replacement_summary

        primary = self._primary(obj)
        return replacement_summary(
            primary, viewer_family=self._viewer_family(),
            is_organizer=self._viewer_is_organizer(primary),
            show_test=self._show_test())

    def get_action_items(self, obj) -> list:
        """Needs-attention flags, same list as Home hero."""
        from .services import signup_action_items

        primary = self._primary(obj)
        return signup_action_items(
            primary, viewer_family=self._viewer_family(),
            is_organizer=self._viewer_is_organizer(primary),
            show_test=self._show_test())

    def get_next_action(self, obj) -> str | None:
        """History-row primary action for this viewer, or None.
        No viewer in context = no action (never guess)."""
        user = self._request_user()
        if not user or not getattr(user, "is_authenticated", False):
            return None
        primary = self._primary(obj)
        if primary.lifecycle_stage not in (
                "waiting_for_pics", "confirmed", "ready_for_post"):
            return None
        from .services import history_next_action, slot_family

        fam_cache = getattr(self, "_viewer_family_cache", None)
        if fam_cache is None:
            fam_cache = self._viewer_family_cache = {}
        if user.pk not in fam_cache:
            fam_cache[user.pk] = get_user_family(user)
        fam = fam_cache[user.pk]
        cook = slot_family(primary, "cook")
        is_host = bool(fam and cook and fam.id == cook.id)
        org_cache = getattr(self, "_organizer_cache", None)
        if org_cache is None:
            org_cache = self._organizer_cache = {}
        program_id = primary.shelter.program_id
        if program_id not in org_cache:
            from apps.programs.permissions import (
                can_coordinate_program,
            )

            org_cache[program_id] = can_coordinate_program(
                user, primary.shelter.program)
        return history_next_action(
            primary, is_host=is_host,
            is_organizer=org_cache[program_id])

    def _host_scrubbed(self, obj):
        from .services import slot_family

        return self._scrubbed(slot_family(self._primary(obj), "cook"))

    def get_photo_count(self, obj) -> int:
        if self._host_scrubbed(obj):
            return 0
        return self._primary(obj).photos.count()

    def get_consented_photo_count(self, obj) -> int:
        if self._host_scrubbed(obj):
            return 0
        return obj.consented_photo_count

    def get_photo_thumbnails(self, obj) -> list:
        """Uploaded photo URLs for the card strip (max 4).

        Empty when nothing was uploaded, so the app shows no strip
        at all rather than placeholders."""
        from apps.core.utils import public_media_url

        if self._host_scrubbed(obj):
            return []
        urls = []
        # Consented pics only, same rule as photo list/Feed: a
        # withdrawn-consent pic must not thumbnail for Ring 1.
        for photo in self._primary(obj).photos.filter(
                consent_confirmed=True):
            url = (public_media_url(photo.image.url)
                   if photo.image else photo.image_url)
            if url:
                urls.append(url)
            if len(urls) >= 4:
                break
        return urls

    def _contributors(self, obj) -> list:
        """Adult people contributing: host, delivery and
        contributor families. Minors are
        never included; names pass the safe display-name filter;
        avatar is the person's uploaded profile picture or None
        (app renders the character placeholder)."""
        cache = getattr(self, "_contributors_cache", None)
        if cache is None:
            cache = self._contributors_cache = {}
        primary = self._primary(obj)
        if primary.pk in cache:
            return cache[primary.pk]
        from apps.core.utils import display_name, family_avatar_url

        from .services import slot_family

        families = []
        for role in ("cook", "delivery"):
            fam = slot_family(primary, role)
            if fam is not None:
                families.append((fam, role))
        from .services import contributor_families
        for fam in contributor_families(primary):
            families.append((fam, "contributor"))
        people = []
        seen_members = set()
        seen_families = set()
        for fam, role in families:
            if self._scrubbed(fam):
                continue
            adults = []
            for member in fam.members.all():
                if member.is_minor or member.pk in seen_members:
                    continue
                name = display_name(member.name, "")
                if not name:
                    continue
                seen_members.add(member.pk)
                from apps.core.utils import adult_avatar_url
                avatar = adult_avatar_url(
                    getattr(member, "user", None))
                adults.append({"name": name, "avatar_url": avatar,
                               "role": role, "family_id": str(fam.id),
                               "family_name": display_name(fam.name)})
            if adults:
                people.extend(adults)
            elif fam.pk not in seen_families:
                # Family with no named adult on file still shows as
                # one contributing circle under its family name.
                seen_families.add(fam.pk)
                people.append({
                    "name": display_name(fam.name),
                    "avatar_url": family_avatar_url(fam),
                    "role": role, "family_id": str(fam.id),
                    "family_name": display_name(fam.name)})
        cache[primary.pk] = people
        return people

    def get_contributors(self, obj) -> list:
        return self._contributors(obj)[:12]

    def get_contributor_count(self, obj) -> int:
        return len(self._contributors(obj))

    def get_contributor_family_ids(self, obj) -> list:
        # Family ids only (no names/phones): lets the app's Mine
        # filter include contributor-only Signups (#79 follow-up).
        from .services import contributor_families

        return [str(fam.pk)
                for fam in contributor_families(self._primary(obj))
                if not self._scrubbed(fam)]

    def get_post_caption(self, obj) -> str | None:
        if obj.lifecycle_stage not in ("ready_for_post", "completed"):
            return None
        if self._host_scrubbed(obj):
            return None
        # Edited caption wins; after posting this is the frozen
        # final text. Auto caption only when never edited.
        from .services import thank_you_caption_state
        return thank_you_caption_state(obj)["caption"]

    def _group_party(self, obj):
        # Internal mirror row (host address fallback); not exposed.
        primary = self._primary(obj)
        cache = getattr(self, "_group_party_cache", None)
        if cache is None:
            cache = self._group_party_cache = {}
        if primary.pk not in cache:
            from .services import _primary_party

            cache[primary.pk] = _primary_party(primary)
        return cache[primary.pk]

    def get_group(self, obj) -> dict | None:
        """Grouped Signup summary (null when solo): primary, linked
        shelters with per-shelter meals, combined total, and the
        one delivery pickup (host family's place; street address
        only for the Signup team / coordinator)."""
        grouped = self._grouped(obj)
        if len(grouped) < 2:
            return None
        primary = grouped[0]
        party = self._group_party(obj)
        from .services import slot_family as _host_slot
        host = _host_slot(primary, "cook")
        pickup = None
        if host is not None:
            request = self.context.get("request")
            user = getattr(request, "user", None)
            fam = get_user_family(user)
            from .services import contributor_families
            from .services import slot_family as _slot_family
            _delivery = _slot_family(primary, "delivery")
            allowed = bool(user and user.is_authenticated and (
                is_coordinator(user, program=primary.shelter.program)
                or (fam and _delivery and fam.id == _delivery.id)
                or (fam and fam.id == host.id)
                or (fam and fam.id in {
                    f.id for f in contributor_families(primary)})))
            host_scrubbed = self._scrubbed(host)
            pickup = {
                "label": "Host family's place",
                "host_family": ("Host taken" if host_scrubbed
                                else host.name),
                "address": ((party.address if party and party.address
                             else host.home_address)
                            if allowed and not host_scrubbed else None),
            }
        linked = [self._shelter_entry(primary, g) for g in grouped[1:]]
        return {
            "id": str(primary.id),
            "primary_shift_id": str(primary.id),
            "basis": ("city_area" if any(
                g.group_basis == "city_area" for g in grouped[1:])
                else "distance"),
            "shelters": [self._shelter_entry(primary, primary)] + linked,
            "linked_shifts": linked,
            "total_meals": sum(g.meals_needed for g in grouped),
            "delivery_pickup": pickup,
        }


class ShiftOfferSerializer(serializers.ModelSerializer):
    shift = ShiftSerializer(read_only=True)
    family = PublicFamilySerializer(read_only=True)
    expires_at = serializers.SerializerMethodField()

    class Meta:
        model = ShiftOffer
        fields = ["id", "shift", "family", "status", "role", "source",
                  "invited_by", "accepted_role", "terminal_reason",
                  "reminders_sent", "offered_at",
                  "expires_at",
                  "responded_at", "decline_reason", "created_at", "updated_at"]
        read_only_fields = fields

    def get_expires_at(self, obj):
        if obj.status != ShiftOffer.Status.OFFERED:
            return None
        from .services import offer_expires_at
        return offer_expires_at(obj).isoformat()



class DeliveryRunSerializer(serializers.ModelSerializer):
    shift = ShiftSerializer(read_only=True)
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = DeliveryRun
        fields = ["id", "shift", "family", "status", "driver_name", "pickup_time",
                  "delivered_at", "meals_delivered", "notes",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "shift", "family", "created_at", "updated_at"]


class PhotoSerializer(serializers.ModelSerializer):
    can_delete = serializers.SerializerMethodField()
    url = serializers.SerializerMethodField()
    selected = serializers.SerializerMethodField()
    sort_order = serializers.SerializerMethodField()

    class Meta:
        model = Photo
        fields = ["id", "uploaded_by", "shift", "party", "delivery_run",
                  "image", "image_url", "url", "can_delete",
                  "caption", "consent_confirmed",
                  "selected", "sort_order",
                  "selected_for_post", "post_sort_order",
                  "created_at", "updated_at"]
        # Selection/order change only through the organizer editor
        # (PATCH shifts/<id>/post/), never on upload.
        read_only_fields = ["id", "uploaded_by", "can_delete", "url",
                            "selected", "sort_order",
                            "selected_for_post", "post_sort_order",
                            "created_at", "updated_at"]

    def get_url(self, obj) -> str:
        from apps.core.utils import photo_public_url
        return photo_public_url(obj)

    def get_selected(self, obj) -> bool:
        # Effective selection: consent is rechecked on read.
        return bool(obj.selected_for_post and obj.consent_confirmed)

    def get_sort_order(self, obj) -> int | None:
        return obj.post_sort_order if self.get_selected(obj) else None

    def get_can_delete(self, obj) -> bool:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        if obj.uploaded_by_id == user.id:
            return True
        fam = get_user_family(user)
        if fam is not None:
            if obj.party_id and obj.party.host_family_id == fam.id:
                return True
            if obj.shift_id:
                from .services import primary_of, slot_family
                cook = slot_family(primary_of(obj.shift), "cook")
                if cook is not None and cook.id == fam.id:
                    return True
        program = None
        if obj.shift_id:
            program = obj.shift.shelter.program
        elif obj.party_id:
            program = obj.party.program
        return bool(program and is_coordinator(user, program=program))


class ServiceRecordSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)
    shelter_name = serializers.SerializerMethodField()

    class Meta:
        model = ServiceRecord
        fields = ["id", "family", "shelter", "shelter_name", "shift",
                  "party", "service_date", "kind", "meals_served",
                  "verified", "source", "created_at"]
        read_only_fields = fields

    def get_shelter_name(self, obj):
        return obj.shelter.name if obj.shelter_id else None


class ShelterMenuSelectionSerializer(serializers.ModelSerializer):
    menu_item_detail = MenuItemSerializer(source="menu_item", read_only=True)
    effective_serves = serializers.SerializerMethodField()

    class Meta:
        model = ShelterMenuSelection
        fields = ["id", "shelter", "menu_item", "menu_item_detail", "is_active",
                  "serves_override", "effective_serves", "sort_order", "notes",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "shelter", "menu_item_detail",
                            "effective_serves", "created_at", "updated_at"]

    def get_effective_serves(self, obj) -> int:
        return obj.serves_override or obj.menu_item.serves


class ShiftApplicationSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)
    shift_date = serializers.DateField(source="shift.date", read_only=True)
    shelter_name = serializers.CharField(
        source="shift.shelter.name", read_only=True)
    # Fairness vs this Signup's shelter, for the approve decision.
    fairness = serializers.SerializerMethodField()

    class Meta:
        model = ShiftApplication
        fields = ["id", "shift", "shift_date", "shelter_name", "family",
                  "role", "status", "message", "fairness",
                  "reviewed_by", "reviewed_at",
                  "rejection_reason", "created_at", "updated_at"]
        read_only_fields = fields


    def get_fairness(self, obj) -> dict:
        return fairness_from_context(self, obj.family, obj.shift.shelter)


class ReplacementRequestSerializer(serializers.ModelSerializer):
    requested_by_family = PublicFamilySerializer(read_only=True)
    claimed_by_family = PublicFamilySerializer(read_only=True)
    shift_date = serializers.DateField(source="shift.date", read_only=True)
    shelter = serializers.SerializerMethodField()
    meals_needed = serializers.IntegerField(
        source="shift.meals_needed", read_only=True)
    is_mine = serializers.SerializerMethodField()
    # The Signups list shows one card per grouped Signup (the
    # primary); a request opened on a linked shelter must fold
    # onto that card, not vanish with the hidden linked shift.
    primary_shift_id = serializers.SerializerMethodField()
    is_claimed_by_me = serializers.SerializerMethodField()
    # Organizer for this shelter (its coordinator, the program
    # supervisor, or admin) — an organizer who does not volunteer
    # still needs the open request in Needs action.
    can_coordinate_shelter = serializers.SerializerMethodField()
    # Exactly who the confirm/decline endpoints accept: the
    # requesting family or that organizer. The card shows
    # "Confirm substitute" from this, never from a guess.
    can_confirm = serializers.SerializerMethodField()
    # Fairness of the claiming family vs this shelter (confirm
    # decision); null until someone claims.
    claimed_by_fairness = serializers.SerializerMethodField()

    class Meta:
        model = ReplacementRequest
        fields = ["id", "shift", "primary_shift_id", "shift_date",
                  "shelter", "meals_needed",
                  "offer", "requested_by_family", "claimed_by_family",
                  "claimed_by_fairness",
                  "role", "status", "note", "is_mine",
                  "is_claimed_by_me", "can_coordinate_shelter",
                  "can_confirm", "claimed_at",
                  "confirmed_at", "created_at", "updated_at"]
        read_only_fields = fields

    def _family(self):
        if not hasattr(self, "_family_cache"):
            request = self.context.get("request")
            self._family_cache = get_user_family(
                getattr(request, "user", None))
        return self._family_cache

    def get_shelter(self, obj) -> dict:
        return PublicShelterSerializer(
            obj.shift.shelter, context=self.context).data

    def get_primary_shift_id(self, obj) -> str:
        return str(obj.shift.primary_shift_id or obj.shift_id)

    def get_is_mine(self, obj) -> bool:
        fam = self._family()
        return bool(fam and fam.id == obj.requested_by_family_id)

    def get_is_claimed_by_me(self, obj) -> bool:
        fam = self._family()
        return bool(fam and obj.claimed_by_family_id
                    and fam.id == obj.claimed_by_family_id)

    def get_can_coordinate_shelter(self, obj) -> bool:
        cache = getattr(self, "_coordinate_cache", None)
        if cache is None:
            cache = self._coordinate_cache = {}
        shelter_id = obj.shift.shelter_id
        if shelter_id not in cache:
            from apps.programs.permissions import can_coordinate_shelter

            request = self.context.get("request")
            cache[shelter_id] = can_coordinate_shelter(
                getattr(request, "user", None), obj.shift.shelter)
        return cache[shelter_id]

    def get_can_confirm(self, obj) -> bool:
        return bool(self.get_is_mine(obj)
                    or self.get_can_coordinate_shelter(obj))

    def get_claimed_by_fairness(self, obj) -> dict | None:
        if not obj.claimed_by_family_id:
            return None
        # The replacement list is program-visible (volunteers claim
        # from it); a claimant's service history is only for the
        # family deciding the swap and organizers.
        fam = self._family()
        if not (fam and fam.id in (obj.requested_by_family_id,
                                    obj.claimed_by_family_id)):
            if not self.get_can_coordinate_shelter(obj):
                return None
        return fairness_from_context(
            self, obj.claimed_by_family, obj.shift.shelter)
