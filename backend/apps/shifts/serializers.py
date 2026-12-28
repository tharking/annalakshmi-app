from rest_framework import serializers

from apps.core.permissions import get_user_family, is_coordinator
from apps.families.serializers import PublicFamilySerializer
from apps.shelters.serializers import PublicShelterSerializer

from .fairness import fairness_from_context
from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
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
    party_id = serializers.SerializerMethodField()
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
    supplies_checklist = serializers.SerializerMethodField()
    pending_applications = serializers.SerializerMethodField()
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
                  "supplies_checklist", "supply_claims",
                  "payment_handles", "contribute_cta", "is_team_member",
                  "notes",
                  "assigned_family", "cook_family", "delivery_family",
                  "party_id", "primary_shift_id", "is_primary",
                  "is_linked", "linked_shifts", "group_basis", "group",
                  "pending_applications", "delivery_details",
                  "contributors", "contributor_count",
                  "contributor_family_ids",
                  "photo_thumbnails",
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
        request = self.context.get("request")
        return getattr(request, "user", None)

    def get_menu_mode(self, obj) -> str:
        return self._primary(obj).menu_mode

    def get_supply_claims(self, obj) -> list:
        primary = self._primary(obj)
        if primary.menu_mode != "in_app":
            return []
        from .services import supply_claim_rows

        return supply_claim_rows(primary)

    def get_payment_handles(self, obj) -> dict | None:
        """Host Zelle/Venmo/PayPal: Signup team + organizers only."""
        from .services import payment_handles_payload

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
                    result = PublicFamilySerializer(offer.family).data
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

    def get_pending_applications(self, obj) -> int:
        # Organizers only: families asked count is queue detail.
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return 0
        if not is_coordinator(user, program=obj.shelter.program):
            return 0
        primary = self._primary(obj)
        return primary.applications.filter(status="pending").count()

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
        pickup_address = (party.address if party and party.address
                          else (cook.home_address if cook else ""))
        host_contact = None
        if cook is not None:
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
                "host_family": cook.name if cook else None,
                "address": pickup_address or None,
                "time": (primary.start_time.isoformat()
                         if primary.start_time else None),
                "host_contact": host_contact,
            },
            "dropoffs": [{
                "shelter_id": str(g.shelter_id),
                "name": g.shelter.name,
                "address": g.shelter.address,
                "notes": g.shelter.notes or "",
                "city": g.shelter.city,
                "area": g.shelter.area,
                "contact_name": g.shelter.contact_name,
                "contact_phone": g.shelter.contact_phone,
                "meals_needed": g.meals_needed,
            } for g in grouped],
            "total_meals": sum(g.meals_needed for g in grouped),
        }

    def get_menu_names(self, obj) -> list:
        primary = self._primary(obj)
        if primary.menu_mode != "in_app":
            return []
        return [m.name for m in primary.menu_items.all()]

    def get_supplies_checklist(self, obj) -> list:
        from .services import supplies_checklist

        return supplies_checklist(self._primary(obj))

    def get_menu_items_detail(self, obj) -> list:
        primary = self._primary(obj)
        if primary.menu_mode != "in_app":
            return []
        return MenuItemSerializer(primary.menu_items.all(), many=True).data

    def get_host_attendees(self, obj) -> str:
        return self._primary(obj).host_attendees

    def get_host_meal(self, obj) -> str:
        return self._primary(obj).host_meal

    def get_host_meals_count(self, obj) -> int | None:
        return self._primary(obj).host_meals_count

    def get_host_submitted_at(self, obj):
        return self._primary(obj).host_submitted_at

    def get_posted_at(self, obj):
        return self._primary(obj).posted_at

    def get_photo_count(self, obj) -> int:
        return self._primary(obj).photos.count()

    def get_consented_photo_count(self, obj) -> int:
        return obj.consented_photo_count

    def get_photo_thumbnails(self, obj) -> list:
        """Uploaded photo URLs for the card strip (max 4).

        Empty when nothing was uploaded, so the app shows no strip
        at all rather than placeholders."""
        from apps.core.utils import public_media_url

        urls = []
        for photo in self._primary(obj).photos.all():
            url = (public_media_url(photo.image.url)
                   if photo.image else photo.image_url)
            if url:
                urls.append(url)
            if len(urls) >= 4:
                break
        return urls

    def _contributors(self, obj) -> list:
        """Adult people contributing: host family, delivery family
        and accepted cook-together joiner families. Minors are
        never included; names pass the safe display-name filter;
        avatar is the person's uploaded profile picture or None
        (app renders the character placeholder)."""
        cache = getattr(self, "_contributors_cache", None)
        if cache is None:
            cache = self._contributors_cache = {}
        primary = self._primary(obj)
        if primary.pk in cache:
            return cache[primary.pk]
        from apps.core.utils import display_name, public_media_url

        from .services import slot_family

        families = []
        for role in ("cook", "delivery"):
            fam = slot_family(primary, role)
            if fam is not None:
                families.append((fam, role))
        from .services import contributor_families
        for fam in contributor_families(primary):
            families.append((fam, "contributor"))
        party = self._group_party(obj)
        if party is not None:
            for join in party.join_requests.all():
                if join.status == "accepted":
                    families.append((join.family, "joiner"))
        people = []
        seen_members = set()
        seen_families = set()
        for fam, role in families:
            adults = []
            for member in fam.members.all():
                if member.is_minor or member.pk in seen_members:
                    continue
                name = display_name(member.name, "")
                if not name:
                    continue
                seen_members.add(member.pk)
                avatar = None
                user = getattr(member, "user", None)
                if user is not None and user.profile_picture:
                    avatar = public_media_url(user.profile_picture.url)
                adults.append({"name": name, "avatar_url": avatar,
                               "role": role,
                               "family_name": display_name(fam.name)})
            if adults:
                people.extend(adults)
            elif fam.pk not in seen_families:
                # Family with no named adult on file still shows as
                # one contributing circle under its family name.
                seen_families.add(fam.pk)
                people.append({
                    "name": display_name(fam.name), "avatar_url": None,
                    "role": role, "family_name": display_name(fam.name)})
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
                for fam in contributor_families(self._primary(obj))]

    def get_post_caption(self, obj) -> str | None:
        if obj.lifecycle_stage not in ("ready_for_post", "completed"):
            return None
        from .services import sunday_post_caption
        return sunday_post_caption(obj)

    def get_party_id(self, obj) -> str | None:
        party = self._group_party(obj)
        return str(party.id) if party else None

    def _group_party(self, obj):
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
        shelters with per-shelter meals, combined total, the one
        party and the one delivery pickup (host family's place;
        street address only for host / accepted guests / coordinator,
        same rule as the party address)."""
        grouped = self._grouped(obj)
        if len(grouped) < 2:
            return None
        primary = grouped[0]
        party = self._group_party(obj)
        pickup = None
        if party is not None:
            request = self.context.get("request")
            user = getattr(request, "user", None)
            fam = get_user_family(user)
            from .services import slot_family as _slot_family
            _delivery = _slot_family(primary, "delivery")
            allowed = bool(user and user.is_authenticated and (
                is_coordinator(user, program=primary.shelter.program)
                or (fam and _delivery and fam.id == _delivery.id)
                or (fam and fam.id == party.host_family_id)
                or (fam and party.join_requests.filter(
                    family=fam,
                    status=JoinRequest.Status.ACCEPTED).exists())))
            pickup = {
                "label": "Host family's place",
                "host_family": party.host_family.name,
                "address": party.address if allowed else None,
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
            "party_id": str(party.id) if party else None,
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



class CookingPartySerializer(serializers.ModelSerializer):
    """Address only for host family, accepted guests, or a coordinator."""

    host_family = PublicFamilySerializer(read_only=True)
    menu_items = MenuItemSerializer(many=True, read_only=True)
    accepted_guest_count = serializers.ReadOnlyField()
    my_join_status = serializers.SerializerMethodField()
    my_join_request_id = serializers.SerializerMethodField()
    group_shelters = serializers.SerializerMethodField()
    primary_shift_id = serializers.SerializerMethodField()
    linked_shifts = serializers.SerializerMethodField()
    supplies_checklist = serializers.SerializerMethodField()

    class Meta:
        model = CookingParty
        fields = ["id", "host_family", "program", "shift",
                  "primary_shift_id", "total_meals", "group_shelters",
                  "linked_shifts", "title", "date",
                  "start_time",
                  "address", "capacity_guests", "accepted_guest_count",
                  "status", "menu_items", "supplies_checklist", "notes", "my_join_status",
                  "my_join_request_id",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "host_family", "program", "status",
                            "primary_shift_id", "total_meals",
                            "group_shelters", "linked_shifts",
                            "created_at", "updated_at"]
        extra_kwargs = {"shift": {"required": False, "allow_null": True}}

    def _grouped(self, obj):
        if not obj.shift_id:
            return []
        from .services import grouped_shifts

        return grouped_shifts(obj.shift)

    def get_primary_shift_id(self, obj) -> str | None:
        grouped = self._grouped(obj)
        return str(grouped[0].id) if len(grouped) > 1 else None

    def get_group_shelters(self, obj) -> list:
        grouped = self._grouped(obj)
        if len(grouped) < 2:
            return []
        return [{"shift_id": str(g.id), "shelter_id": str(g.shelter_id),
                 "name": g.shelter.name,
                 "meals_needed": g.meals_needed,
                 "is_primary": g.pk == grouped[0].pk}
                for g in grouped]

    def get_linked_shifts(self, obj) -> list:
        return [g for g in self.get_group_shelters(obj)
                if not g["is_primary"]]

    def get_supplies_checklist(self, obj) -> list:
        if not obj.shift_id:
            return []
        from .services import primary_of, supplies_checklist

        return supplies_checklist(primary_of(obj.shift))

    def get_my_join_status(self, obj) -> str | None:
        request = self.context.get("request")
        fam = get_user_family(getattr(request, "user", None))
        if not fam:
            return None
        jr = obj.join_requests.filter(family=fam).order_by("-created_at").first()
        return jr.status if jr else None

    def get_my_join_request_id(self, obj) -> str | None:
        request = self.context.get("request")
        fam = get_user_family(getattr(request, "user", None))
        if not fam:
            return None
        jr = obj.join_requests.filter(
            family=fam, status__in=["pending", "accepted"]
        ).order_by("-created_at").first()
        return str(jr.id) if jr else None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        fam = get_user_family(user)
        program = instance.program or (
            instance.shift.shelter.program if instance.shift_id else None)
        allowed = bool(user and user.is_authenticated and (
            is_coordinator(user, program=program)
            or (fam and fam.id == instance.host_family_id)
            or (fam and instance.join_requests.filter(
                family=fam, status=JoinRequest.Status.ACCEPTED).exists())))
        if not allowed:
            data["address"] = None  # shared only after the host accepts
        # Invite card menu shows only for menu_mode=in_app; payment
        # handles are never on the party/share payload (Phase 3).
        if instance.shift_id:
            from .services import primary_of

            if primary_of(instance.shift).menu_mode != "in_app":
                data["menu_items"] = []
        return data


class JoinRequestSerializer(serializers.ModelSerializer):
    family = PublicFamilySerializer(read_only=True)

    class Meta:
        model = JoinRequest
        fields = ["id", "party", "family", "status", "guest_count", "message",
                  "responded_at", "created_at", "updated_at"]
        read_only_fields = ["id", "family", "status", "responded_at",
                            "created_at", "updated_at"]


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

    class Meta:
        model = Photo
        fields = ["id", "uploaded_by", "shift", "party", "delivery_run",
                  "image", "image_url", "can_delete",
                  "caption", "consent_confirmed", "created_at", "updated_at"]
        read_only_fields = ["id", "uploaded_by", "can_delete",
                            "created_at", "updated_at"]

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
