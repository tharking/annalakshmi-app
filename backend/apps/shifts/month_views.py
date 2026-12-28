"""GET shifts/months/ — months containing a visible Signup card.

The Signups pager steps to the nearest month with at least one card
matching the applied filters (issue #79), instead of paging through
empty calendar months. This endpoint replicates the mobile list
predicates (MainScreens ShiftsScreen matches()/visibleParties) so
the arrows never land on a month the list would render empty:

- primary Signups only, program-scoped like GET shifts/, past
  open/offered/cancelled excluded like the default list;
- needs section: needs_host / needs_delivery / needs_menu /
  pending_pics / ready_to_post / completed (derived stage);
- when section: upcoming (date >= today) / past (date < today);
- mine section: mine / my_hosting / my_delivering, where mine also
  covers an accepted/completed contributor, a pending application,
  an offered offer, or a live replacement requested/claimed by
  the family;
- shelter section: primary or linked shelter (or the chosen live
  replacement's shelter);
- cook_together section: a party hangs off the Signup;
- sections combine with match=all|any;
- party-only cards (future open parties whose Signup is not a
  visible primary card that month) follow visibleParties: hidden
  when a needs filter is applied without cook_together, shelter
  matches linked shelters only, mine matches a join request.
"""
from django.db.models import Q
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.programs.models import ProgramMembership
from apps.programs.permissions import can_coordinate_shelter, user_program_ids

from .models import (
    CookingParty,
    ReplacementRequest,
    Shift,
    ShiftApplication,
    ShiftOffer,
)

NEEDS_KEYS = {
    "needs_host", "needs_delivery", "needs_menu",
    "pending_pics", "ready_to_post", "completed",
}
MINE_KEYS = {"mine", "my_hosting", "my_delivering"}
WHEN_KEYS = {"upcoming", "past"}
PAST_STAGES = {"waiting_for_pics", "ready_to_post", "completed"}


def _csv(request, name):
    raw = request.query_params.get(name, "")
    return [v.strip() for v in raw.split(",") if v.strip()]


def _slot_family_id(shift, slot):
    """Accepted/completed cook or delivery family id (serializer _slot)."""
    for offer in shift.offers.all():
        if offer.status in ("accepted", "completed") and (
                offer.role == "cook_delivery" or offer.role == slot):
            return offer.family_id
    return None


def _effective_stage(shift, today, cook_id):
    stage = shift.lifecycle_stage
    if shift.date > today and stage in PAST_STAGES:
        return "confirmed" if cook_id else "unassigned"
    return stage


class ShiftMonthsView(APIView):
    """GET shifts/months/?program&needs&mine&when&shelter&cook_together&match

    Returns {"months": ["2026-09", ...]} sorted ascending: every
    month with at least one Signup card matching the filters.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        needs = _csv(request, "needs")
        mine_keys = _csv(request, "mine")
        when_keys = _csv(request, "when")
        shelters = _csv(request, "shelter")
        cook_together = request.query_params.get(
            "cook_together", "").lower() in ("1", "true", "yes")
        match = request.query_params.get("match", "all")
        if set(needs) - NEEDS_KEYS:
            return Response(
                {"detail": f"needs must be from {sorted(NEEDS_KEYS)}."},
                status=400)
        if set(mine_keys) - MINE_KEYS:
            return Response(
                {"detail": f"mine must be from {sorted(MINE_KEYS)}."},
                status=400)
        if set(when_keys) - WHEN_KEYS:
            return Response(
                {"detail": f"when must be from {sorted(WHEN_KEYS)}."},
                status=400)
        if match not in ("all", "any"):
            return Response({"detail": "match must be all or any."},
                            status=400)
        program_slug = request.query_params.get("program")
        today = timezone.localdate()
        family = get_user_family(request.user)
        family_id = family.id if family else None
        program_ids = user_program_ids(request.user)

        shifts = (Shift.objects.filter(primary_shift__isnull=True)
                  .select_related("shelter", "shelter__program")
                  .prefetch_related("offers", "menu_items", "parties",
                                    "linked_shifts__shelter"))
        if program_ids is not None:
            shifts = shifts.filter(shelter__program_id__in=program_ids)
        if program_slug:
            shifts = shifts.filter(shelter__program__slug=program_slug)
        shifts = shifts.exclude(
            date__lt=today,
            status__in=[Shift.Status.OPEN, Shift.Status.OFFERED,
                        Shift.Status.CANCELLED])
        shifts = list(shifts)
        visible_shift_ids = {s.id for s in shifts}

        # Mine extras, keyed exactly like the mobile maps: pending
        # application / offered offer by their own shift id, live
        # replacement folded onto primary or linked shift.
        application_shift_ids = set()
        offered_shift_ids = set()
        if family_id:
            application_shift_ids = set(ShiftApplication.objects.filter(
                family_id=family_id,
                status=ShiftApplication.Status.PENDING,
            ).values_list("shift_id", flat=True))
            offered_shift_ids = set(ShiftOffer.objects.filter(
                family_id=family_id, status=ShiftOffer.Status.OFFERED,
            ).values_list("shift_id", flat=True))
        replacements = (ReplacementRequest.objects.filter(
            status__in=[ReplacementRequest.Status.OPEN,
                        ReplacementRequest.Status.CLAIMED])
            .select_related("shift__shelter__program"))
        if program_ids is not None:
            replacements = replacements.filter(
                shift__shelter__program_id__in=program_ids)
        if program_slug:
            replacements = replacements.filter(
                shift__shelter__program__slug=program_slug)
        replacements = list(replacements)
        is_volunteer = bool(family_id and ProgramMembership.objects.filter(
            family_id=family_id,
            status=ProgramMembership.Status.ACTIVE,
            **({"program__slug": program_slug} if program_slug else {}),
        ).exists())

        def replacement_rank(r):
            is_mine = bool(family_id
                           and r.requested_by_family_id == family_id)
            claimed_by_me = bool(family_id and r.claimed_by_family_id
                                 and r.claimed_by_family_id == family_id)
            can_coordinate = can_coordinate_shelter(
                request.user, r.shift.shelter)
            if r.status == "claimed" and (is_mine or can_coordinate):
                return 0
            if r.status == "open" and (is_mine or can_coordinate):
                return 1
            if r.status == "open" and is_volunteer and not is_mine:
                return 2
            if r.status == "claimed" and claimed_by_me:
                return 3
            return 4

        replacement_by_shift = {}
        for r in replacements:
            key = r.shift.primary_shift_id or r.shift_id
            current = replacement_by_shift.get(key)
            if current is None or replacement_rank(r) < replacement_rank(
                    current):
                replacement_by_shift[key] = r
        # Mobile extrasFor also finds a replacement keyed by a linked
        # shift id; live replacements key by primary above, and the
        # linked lookup only matters for rows whose primary pointer
        # changed after creation. Keep the primary map authoritative.

        def needs_pred(shift, key, stage, cook_id, delivery_id):
            future = shift.date >= today
            if key == "needs_host":
                return future and not cook_id and stage not in (
                    "completed", "cancelled")
            if key == "needs_delivery":
                return future and not delivery_id and stage not in (
                    "completed", "cancelled")
            if key == "needs_menu":
                menu_names = ([m.name for m in shift.menu_items.all()]
                              if shift.menu_mode == "in_app" else [])
                return future and bool(cook_id) and not menu_names \
                    and stage not in ("completed", "cancelled")
            if key == "pending_pics":
                return stage == "waiting_for_pics"
            if key == "ready_to_post":
                return stage == "ready_for_post"
            return stage == "completed"

        def mine_pred(shift, key, cook_id, delivery_id):
            if not family_id:
                return False
            if key == "my_hosting":
                return cook_id == family_id
            if key == "my_delivering":
                return delivery_id == family_id
            replacement = replacement_by_shift.get(shift.id)
            contributor = any(
                offer.family_id == family_id
                and offer.role == "contributor"
                and offer.status in ("accepted", "completed")
                for offer in shift.offers.all())
            return bool(
                cook_id == family_id or delivery_id == family_id
                or contributor
                or shift.id in application_shift_ids
                or shift.id in offered_shift_ids
                or (replacement and (
                    replacement.requested_by_family_id == family_id
                    or replacement.claimed_by_family_id == family_id)))

        def shelter_pred(shift):
            ids = {str(shift.shelter_id), shift.shelter.name}
            for linked in shift.linked_shifts.all():
                ids.add(str(linked.shelter_id))
                ids.add(linked.shelter.name)
            replacement = replacement_by_shift.get(shift.id)
            if replacement:
                ids.add(str(replacement.shift.shelter_id))
            return any(s in ids for s in shelters)

        months = set()
        for shift in shifts:
            cook_id = _slot_family_id(shift, "cook")
            delivery_id = _slot_family_id(shift, "delivery")
            stage = _effective_stage(shift, today, cook_id)
            sections = []
            if needs:
                sections.append(any(
                    needs_pred(shift, k, stage, cook_id, delivery_id)
                    for k in needs))
            if mine_keys:
                sections.append(any(
                    mine_pred(shift, k, cook_id, delivery_id)
                    for k in mine_keys))
            if when_keys:
                sections.append(any(
                    (shift.date >= today) == (k == "upcoming")
                    for k in when_keys))
            if shelters:
                sections.append(shelter_pred(shift))
            if cook_together:
                sections.append(bool(shift.parties.all()))
            if not sections or (all(sections) if match == "all"
                                else any(sections)):
                months.add(shift.date.strftime("%Y-%m"))

        # Party-only cards: future open parties (the parties list
        # default) whose Signup is not a visible primary card in the
        # party's month.
        parties = (CookingParty.objects.filter(
            date__gte=today, status=CookingParty.Status.OPEN)
            .select_related("host_family", "program",
                            "shift__shelter__program")
            .prefetch_related("join_requests",
                              "shift__linked_shifts__shelter"))
        if program_ids is not None:
            parties = parties.filter(
                Q(program_id__in=program_ids)
                | Q(program__isnull=True,
                    shift__shelter__program_id__in=program_ids))
        if program_slug:
            parties = parties.filter(program__slug=program_slug)
        for party in parties:
            shift = party.shift
            if shift is not None and shift.id in visible_shift_ids \
                    and shift.date.strftime("%Y-%m") == \
                    party.date.strftime("%Y-%m"):
                continue  # rides on its Signup card, not party-only
            if when_keys and not any(
                    (party.date >= today) == (k == "upcoming")
                    for k in when_keys):
                continue
            if needs and not cook_together:
                continue
            if shelters:
                linked_ids = set()
                if shift is not None:
                    primary_id = shift.primary_shift_id or shift.id
                    # group_shelters lists the whole group; mobile
                    # checks linked_shifts (primary excluded).
                    linked = list(Shift.objects.filter(
                        primary_shift_id=primary_id)
                        .select_related("shelter"))
                    linked_ids = {str(g.shelter_id) for g in linked}
                    linked_ids |= {g.shelter.name for g in linked}
                if not any(s in linked_ids for s in shelters):
                    continue
            if mine_keys:
                joined = bool(family_id and any(
                    jr.family_id == family_id
                    for jr in party.join_requests.all()))
                if not joined:
                    continue
            months.add(party.date.strftime("%Y-%m"))

        return Response({"months": sorted(months)})
