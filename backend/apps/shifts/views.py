from datetime import date as date_cls

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family, is_coordinator
from apps.programs.models import Program, ProgramMembership, get_default_program
from apps.programs.permissions import (
    can_access_program,
    can_coordinate_program,
    can_coordinate_shelter,
    is_global_admin,
    roles_for_program,
    user_program_ids,
)
from apps.shelters.models import Shelter

from . import services
from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    MenuItem,
    ReplacementRequest,
    Shift,
    ShiftOffer,
    WaitlistEntry,
)
from .serializers import (
    CookingPartySerializer,
    DeliveryRunSerializer,
    JoinRequestSerializer,
    MenuItemSerializer,
    PhotoSerializer,
    ShiftOfferSerializer,
    ShiftSerializer,
    WaitlistEntrySerializer,
)


def _require_family(request):
    fam = get_user_family(request.user)
    if fam is None:
        return None, Response(
            {"detail": "Register your family first (POST families/), or ask a "
                       "organizer to add you."}, status=400)
    return fam, None


QUEUE_STAGES = ("ready_for_post", "waiting_for_pics")
_QUEUE_ALIASES = {
    "ready_waiting": QUEUE_STAGES,
    "ready": ("ready_for_post",),
    "waiting": ("waiting_for_pics",),
    "ready_for_post": ("ready_for_post",),
    "waiting_for_pics": ("waiting_for_pics",),
}


def parse_stage_filter(request, queue_only=False):
    """(stages_tuple_or_None, error_response).

    Unified lifecycle filter: ?stage=ready_for_post,waiting_for_pics
    (comma list, single value still works) or the queue shorthand
    ?queue=ready_waiting|ready|waiting. Both together intersect.
    Unknown values are a 400, never a silently empty list."""
    stages = None
    raw_stage = request.query_params.get("stage")
    if raw_stage:
        parsed = tuple(v.strip() for v in raw_stage.split(",") if v.strip())
        unknown = [v for v in parsed if v not in Shift.Stage.values]
        if unknown or not parsed:
            return None, Response(
                {"detail": "stage must be one or more of "
                           f"{Shift.Stage.values} (comma-separated)."},
                status=400)
        if queue_only and any(v not in QUEUE_STAGES for v in parsed):
            return None, Response(
                {"detail": "This queue only holds ready_for_post and "
                           "waiting_for_pics Sundays."}, status=400)
        stages = parsed
    raw_queue = request.query_params.get("queue")
    if raw_queue:
        queue_stages = _QUEUE_ALIASES.get(raw_queue.strip())
        if queue_stages is None:
            return None, Response(
                {"detail": "queue must be ready_waiting, ready or waiting."},
                status=400)
        stages = tuple(v for v in queue_stages
                       if stages is None or v in stages)
    return stages, None


def queue_sort(rows):
    """Ready first (post it), then waiting (chase it), oldest first."""
    order = {"ready_for_post": 0, "waiting_for_pics": 1}
    return sorted(rows, key=lambda sh: (
        order.get(sh.lifecycle_stage, 9), sh.date, sh.shelter.name))


class ShiftListView(APIView):
    serializer_class = ShiftSerializer  # for OpenAPI schema
    """GET shifts/?shelter={id}&from=YYYY-MM-DD&to=YYYY-MM-DD
    Unified lifecycle filter: ?stage=ready_for_post,waiting_for_pics
    or ?queue=ready_waiting (ready first, then waiting, oldest
    first). An explicit stage/queue filter lifts the default
    date window, so old waiting Sundays never fall out of view."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        stages, err = parse_stage_filter(request)
        if err:
            return err
        try:
            limit = min(max(int(request.query_params.get("limit", 200)), 1), 500)
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except ValueError:
            return Response(
                {"detail": "limit/offset must be whole numbers."}, status=400)
        # Sundays list shows the primary only; linked shelters ride
        # on its card (linked_shifts/total_meals), never as duplicates.
        qs = Shift.objects.filter(primary_shift__isnull=True) \
            .select_related("shelter", "shelter__program") \
            .prefetch_related("offers__family__members", "menu_items",
                              "parties", "linked_shifts__shelter")
        ids = user_program_ids(request.user)
        if ids is not None:
            qs = qs.filter(shelter__program_id__in=ids)
        if request.query_params.get("program"):
            qs = qs.filter(shelter__program__slug=request.query_params["program"])
        if request.query_params.get("shelter"):
            from django.db.models import Q

            shelter_id = request.query_params["shelter"]
            # Filtering by a linked shelter finds its primary card.
            qs = qs.filter(Q(shelter_id=shelter_id)
                           | Q(linked_shifts__shelter_id=shelter_id)) \
                .distinct()
        for param, lookup in [("from", "date__gte"), ("to", "date__lte")]:
            value = request.query_params.get(param)
            if value:
                try:
                    qs = qs.filter(**{lookup: date_cls.fromisoformat(value)})
                except ValueError:
                    return Response({"detail": f"'{param}' must be YYYY-MM-DD."}, status=400)
        view = request.query_params.get("view")
        if stages is None and view != "needs_action" \
                and not request.query_params.get("from") \
                and not request.query_params.get("to"):
            from datetime import timedelta

            today = timezone.localdate()
            # 14 weeks: Generate Sundays creates 12, so weeks 9-12
            # must be reachable from the one Sundays list. Needs
            # action lifts the window (like the stage filter): an
            # open substitute request must not fall out of view
            # just because its Sunday is further out.
            qs = qs.filter(date__gte=today - timedelta(days=7),
                           date__lte=today + timedelta(days=98))
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        today = timezone.localdate()
        if view == "needs_action":
            # Live substitute requests (open, or claimed awaiting
            # confirmation) on upcoming Sundays, folded onto the
            # primary card when opened on a linked shelter. The
            # shelter filter above already matches linked shelters,
            # so filtering to that shelter keeps the card.
            replacement_primaries = {
                str(primary_id or shift_id)
                for shift_id, primary_id in ReplacementRequest.objects
                .filter(status__in=[ReplacementRequest.Status.OPEN,
                                    ReplacementRequest.Status.CLAIMED],
                        shift__date__gte=today)
                .values_list("shift_id", "shift__primary_shift_id")}
            rows = [sh for sh in qs if sh.lifecycle_stage in (
                "waiting_for_pics", "ready_for_post")
                or (sh.date >= today and sh.lifecycle_stage in (
                    "unassigned", "confirmed"))]
            order = {"ready_for_post": 0, "waiting_for_pics": 1,
                      "unassigned": 3, "confirmed": 4}

            def rank(sh):
                if sh.lifecycle_stage in ("ready_for_post",
                                          "waiting_for_pics"):
                    return order[sh.lifecycle_stage]
                if str(sh.id) in replacement_primaries:
                    return 2
                return order.get(sh.lifecycle_stage, 9)

            rows.sort(key=lambda sh: (rank(sh), sh.date))
            return Response(ShiftSerializer(
                rows[offset:offset + limit], many=True, context={"request": request}).data)
        if stages is not None:
            # Lifecycle stage filter (derived for past Confirmed).
            rows = [sh for sh in qs if sh.lifecycle_stage in stages]
            if set(stages) <= set(QUEUE_STAGES):
                rows = queue_sort(rows)
            return Response(ShiftSerializer(
                rows[offset:offset + limit], many=True, context={"request": request}).data)
        if view != "all":
            # Default: past unassigned/cancelled Sundays are noise,
            # not action items; waiting/ready/completed past stays.
            qs = qs.exclude(date__lt=today, status__in=[
                Shift.Status.OPEN, Shift.Status.OFFERED,
                Shift.Status.CANCELLED])
        return Response(ShiftSerializer(qs[offset:offset + limit], many=True,
                                        context={"request": request}).data)


class ShiftQueueView(APIView):
    """GET shifts/queue/?program={slug}&shelter={id}
    &stage=ready_for_post,waiting_for_pics (or ?queue=ready|waiting)

    The unified Ready/Waiting queue: one list, ready first then
    waiting, oldest first, with counts for both stages (counts
    ignore the stage filter so tabs/badges stay truthful).
    Organizers see their scope (coordinator: own shelters;
    supervisor/admin: program/all); a volunteer sees only Sundays
    their own family hosts. Derived waiting (past Confirmed) is
    included; no date window hides old items."""
    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        stages, err = parse_stage_filter(request, queue_only=True)
        if err:
            return err
        stages = stages or QUEUE_STAGES
        from django.db.models import Q

        qs = (Shift.objects.filter(primary_shift__isnull=True)
              .select_related("shelter", "shelter__program")
              .prefetch_related("offers__family__members", "menu_items",
                                "parties", "photos",
                                "linked_shifts__shelter")
              .filter(Q(status__in=[Shift.Status.READY_FOR_POST,
                                    Shift.Status.WAITING_FOR_PICS])
                      | Q(status=Shift.Status.ASSIGNED,
                          date__lt=timezone.localdate())))
        ids = user_program_ids(request.user)
        if ids is not None:
            qs = qs.filter(shelter__program_id__in=ids)
        if request.query_params.get("program"):
            qs = qs.filter(
                shelter__program__slug=request.query_params["program"])
        if request.query_params.get("shelter"):
            from django.core.exceptions import ValidationError

            try:
                qs = qs.filter(
                    Q(shelter_id=request.query_params["shelter"])
                    | Q(linked_shifts__shelter_id=
                        request.query_params["shelter"])).distinct()
                rows = list(qs)
            except ValidationError:
                return Response({"detail": "shelter must be a shelter id."},
                                status=400)
        else:
            rows = list(qs)
        rows = [sh for sh in rows if sh.lifecycle_stage in QUEUE_STAGES]

        from apps.programs.permissions import (
            coordinator_shelter_ids,
            is_global_admin,
            supervised_program_ids,
        )

        user = request.user
        admin = is_global_admin(user)
        supervised = supervised_program_ids(user)
        coordinated = set(coordinator_shelter_ids(user))
        fam = get_user_family(user)

        def visible(shift):
            if admin or shift.shelter.program_id in supervised \
                    or str(shift.shelter_id) in coordinated:
                return True
            if fam is None:
                return False
            # Prefetched offers: own-host check without a query/row.
            return any(
                offer.family_id == fam.id
                and offer.status in ("accepted", "completed")
                and offer.role in ("cook", "cook_delivery")
                for offer in shift.offers.all())

        rows = queue_sort([sh for sh in rows if visible(sh)])
        counts = {
            "ready_for_post": sum(
                1 for sh in rows if sh.lifecycle_stage == "ready_for_post"),
            "waiting_for_pics": sum(
                1 for sh in rows
                if sh.lifecycle_stage == "waiting_for_pics"),
        }
        counts["total"] = counts["ready_for_post"] + counts["waiting_for_pics"]
        items = []
        for shift in [sh for sh in rows
                      if sh.lifecycle_stage in stages][:200]:
            data = ShiftSerializer(
                shift, context={"request": request}).data
            checklist = services.waiting_for_pics_checklist(shift)
            data["queue_stage"] = shift.lifecycle_stage
            data["checklist"] = checklist["items"]
            data["missing"] = checklist["missing"]
            # Same fields the home-summary lifecycle items carry, so
            # the mobile queue can run on this endpoint alone
            # (caption, pics, host name, last nudge) instead of
            # home-summary's windowed items.
            cook = services.slot_family(shift, "cook")
            nudged = services.last_nudge_at(shift)
            data["family_name"] = cook.name if cook else None
            data["needs_family_name"] = services._placeholder_family(shift)
            data["last_nudged_at"] = (
                nudged.isoformat() if nudged else None)
            data["caption"] = data.get("post_caption")
            data["photos"] = [
                ph.image.url if ph.image else ph.image_url
                for ph in shift.photos.all()
                if ph.image or ph.image_url]
            items.append(data)
        return Response({"counts": counts, "items": items})



class ShiftGenerateView(APIView):
    serializer_class = ShiftSerializer  # for OpenAPI schema
    """POST shifts/generate/ {shelter_id?, weeks?} — coordinator/admin.

    No shelter_id = generate Sunday shifts for every active shelter, then
    offer the soonest open shift per shelter to the fairest-ranked family.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not is_coordinator(request.user):
            return Response({"detail": "Organizer access required."}, status=403)
        weeks = int(request.data.get("weeks") or 12)
        shelter_id = request.data.get("shelter_id") or request.data.get("shelter")
        if shelter_id:
            shelter = get_object_or_404(
                Shelter.objects.select_related("program"), pk=shelter_id)
            if not can_coordinate_program(request.user, shelter.program):
                return Response({"detail": "Not your program."}, status=403)
            shelters = [shelter]
        else:
            # Only shelters in programs the caller coordinates/supervises
            # (global admin: all).
            shelters = list(Shelter.objects.filter(is_active=True)
                            .select_related("program"))
            if not is_global_admin(request.user):
                shelters = [sh for sh in shelters
                            if can_coordinate_program(request.user, sh.program)]
        created, offers, offer_reports = [], [], []
        for shelter in shelters:
            created += services.generate_shifts(shelter, weeks=weeks)
            soonest_open = (Shift.objects.filter(shelter=shelter, status=Shift.Status.OPEN,
                                                 date__gte=timezone.localdate())
                            .order_by("date").first())
            if soonest_open and request.data.get("offer_next", True):
                offer, report = services.offer_shift_with_report(
                    soonest_open)
                offer_reports.append(report)
                if offer:
                    offers.append(offer)
        return Response({
            "created_shifts": ShiftSerializer(created, many=True).data,
            "created_count": len(created),
            "offers": ShiftOfferSerializer(offers, many=True).data,
            # Who was offered, who was skipped (opt-in etc.) and why,
            # so the organizer notice can say it plainly.
            "offer_reports": offer_reports,
        }, status=status.HTTP_201_CREATED)


class MyOffersView(APIView):
    serializer_class = ShiftOfferSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        fam, err = _require_family(request)
        if err:
            return Response([])  # solo user: no offers, not an error
        offers = (ShiftOffer.objects.filter(family=fam)
                  .exclude(shift__primary_shift__isnull=False,
                           status__in=[ShiftOffer.Status.ACCEPTED,
                                       ShiftOffer.Status.COMPLETED])
                  .select_related("shift", "shift__shelter", "family")
                  .order_by("-offered_at"))
        if request.query_params.get("status"):
            offers = offers.filter(status=request.query_params["status"])
        return Response(ShiftOfferSerializer(offers, many=True,
                                             context={"request": request}).data)


class OfferActionView(APIView):
    serializer_class = ShiftOfferSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]
    action = None  # accept | decline | choose-alternate | replacement

    def post(self, request, offer_id):
        fam, err = _require_family(request)
        if err:
            return err
        offer = get_object_or_404(ShiftOffer, pk=offer_id, family=fam)
        if self.action == "accept":
            if offer.shift.date < timezone.localdate():
                return Response(
                    {"detail": "That Sunday has passed, so it can no "
                               "longer be confirmed."}, status=409)
            if offer.status != ShiftOffer.Status.OFFERED:
                return Response({"detail": "This offer is no longer open."}, status=400)
            services.accept_offer(
                offer, group_nearby=services.parse_group_nearby(request.data))
            return Response(ShiftOfferSerializer(offer, context={"request": request}).data)
        if self.action == "decline":
            if offer.status != ShiftOffer.Status.OFFERED:
                return Response({"detail": "This offer is no longer open."}, status=400)
            alternates = services.decline_offer(offer, request.data.get("reason", ""))
            return Response({
                "offer": ShiftOfferSerializer(offer, context={"request": request}).data,
                "alternates": ShiftSerializer(alternates, many=True,
                                              context={"request": request}).data,
                "detail": "No problem. Here are 3 other Sundays — pick one with "
                          "choose-alternate, or join the waitlist / a cooking party.",
            })
        if self.action == "choose-alternate":
            shift_id = request.data.get("shift_id")
            if not shift_id:
                return Response({"detail": "shift_id is required."}, status=400)
            shift = get_object_or_404(
                Shift, pk=shift_id,
                shelter__program=offer.shift.shelter.program)
            if shift.date < timezone.localdate():
                return Response(
                    {"detail": "That Sunday has passed."}, status=409)
            if shift.status != Shift.Status.OPEN:
                return Response({"detail": "That Sunday is no longer open."}, status=400)
            new_offer, _ = ShiftOffer.objects.get_or_create(
                shift=shift, family=fam,
                defaults={"status": ShiftOffer.Status.OFFERED})
            if new_offer.status != ShiftOffer.Status.OFFERED:
                new_offer.status = ShiftOffer.Status.OFFERED
                new_offer.save(update_fields=["status", "updated_at"])
            services.accept_offer(
                new_offer,
                group_nearby=services.parse_group_nearby(request.data))
            return Response(ShiftOfferSerializer(new_offer,
                                                 context={"request": request}).data)
        if self.action == "replacement":
            if offer.status != ShiftOffer.Status.ACCEPTED:
                return Response({"detail": "Only an accepted shift needs a replacement."},
                                status=400)
            req = services.request_replacement(
                offer, note=request.data.get("note", ""))
            from .serializers import ReplacementRequestSerializer

            return Response({
                "detail": "Replacement requested. Your family stays "
                          "assigned until another family claims and the "
                          "swap is confirmed.",
                "replacement": ReplacementRequestSerializer(
                    req, context={"request": request}).data})
        return Response(status=405)


class WaitlistView(APIView):
    serializer_class = WaitlistEntrySerializer  # for OpenAPI schema
    """GET/POST waitlist/ ; GET waitlist/mine/ (same view, mine flag)."""

    permission_classes = [IsAuthenticated]
    mine_only = False

    def get(self, request):
        fam = get_user_family(request.user)
        if self.mine_only:
            if fam is None:
                return Response([])
            qs = WaitlistEntry.objects.filter(family=fam)
            if not request.query_params.get("status"):
                # Own list shows live entries; left/placed history is
                # available with ?status=withdrawn etc.
                qs = qs.filter(status__in=[
                    WaitlistEntry.Status.WAITING,
                    WaitlistEntry.Status.OFFERED])
        elif is_coordinator(request.user):
            qs = WaitlistEntry.objects.all()
            ids = user_program_ids(request.user)
            if ids is not None:
                qs = qs.filter(program_id__in=ids)
        elif fam is not None:
            qs = WaitlistEntry.objects.filter(family=fam)
        else:
            qs = WaitlistEntry.objects.none()
        rows = list(qs.select_related("family", "shelter", "program"))
        from .fairness import fairness_for_families

        context = {"request": request, "fairness_by_family":
                   fairness_for_families(
                       [r.family for r in rows],
                       shelter={r.family_id: r.shelter for r in rows
                                if r.shelter_id})}
        return Response(WaitlistEntrySerializer(
            rows, many=True, context=context).data)

    def post(self, request):
        fam, err = _require_family(request)
        if err:
            return err
        serializer = WaitlistEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        shelter = serializer.validated_data.get("shelter")
        program = shelter.program if shelter else None
        if program is None and request.data.get("program_slug"):
            program = get_object_or_404(Program, slug=request.data["program_slug"],
                                        is_active=True)
        if program is None:
            membership = fam.program_memberships.filter(
                status=ProgramMembership.Status.ACTIVE).first()
            program = membership.program if membership else get_default_program()
        # Volunteer capabilities require explicit program membership;
        # joining a waitlist does not silently create it.
        if not ProgramMembership.objects.filter(
                program=program, family=fam,
                status=ProgramMembership.Status.ACTIVE).exists():
            return Response(
                {"detail": "Join Annalakshmi as a volunteer first "
                           "(signup link), then join the waitlist."},
                status=403)
        entry, created = WaitlistEntry.objects.get_or_create(
            family=fam, shelter=shelter, program=program,
            status=WaitlistEntry.Status.WAITING,
            defaults={"preferred_from": serializer.validated_data.get("preferred_from"),
                      "source": request.data.get("source", "app"),
                      "notes": serializer.validated_data.get("notes", "")})
        return Response(WaitlistEntrySerializer(
            entry, context={"request": request}).data,
            status=201 if created else 200)


class WaitlistLeaveView(APIView):
    """DELETE waitlist/{id}/ — leave your own waitlist entry.

    Soft-withdraws (history kept); leaving twice is idempotent.
    Another family's entry is invisible (404)."""

    serializer_class = WaitlistEntrySerializer
    permission_classes = [IsAuthenticated]

    def delete(self, request, entry_id):
        fam, err = _require_family(request)
        if err:
            return err
        entry = get_object_or_404(
            WaitlistEntry.objects.select_related("shelter", "program"),
            pk=entry_id, family=fam)
        if entry.status == WaitlistEntry.Status.WITHDRAWN:
            return Response(WaitlistEntrySerializer(
                entry, context={"request": request}).data)
        if entry.status not in (WaitlistEntry.Status.WAITING,
                                WaitlistEntry.Status.OFFERED):
            return Response(
                {"detail": "This waitlist entry is already closed.",
                 "code": "waitlist_closed"}, status=409)
        entry.status = WaitlistEntry.Status.WITHDRAWN
        entry.save(update_fields=["status", "updated_at"])
        return Response(WaitlistEntrySerializer(
            entry, context={"request": request}).data)


class PartyListCreateView(APIView):
    serializer_class = CookingPartySerializer  # for OpenAPI schema
    """GET/POST parties/ — cooking parties. Address hidden until accepted."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = CookingParty.objects.select_related(
            "host_family", "program", "shift__shelter__program").prefetch_related(
            "menu_items", "join_requests")
        ids = user_program_ids(request.user)
        if ids is not None:
            from django.db.models import Q

            qs = qs.filter(Q(program_id__in=ids)
                           | Q(program__isnull=True,
                               shift__shelter__program_id__in=ids))
        if request.query_params.get("program"):
            qs = qs.filter(program__slug=request.query_params["program"])
        # Default list is joinable parties only: future (today counts)
        # and open. Past/full/completed parties are history, not an
        # invitation. Explicit ?from=/?status= or ?view=all overrides.
        if request.query_params.get("view") != "all":
            if request.query_params.get("from"):
                try:
                    qs = qs.filter(date__gte=date_cls.fromisoformat(
                        request.query_params["from"]))
                except ValueError:
                    return Response(
                        {"detail": "'from' must be YYYY-MM-DD."}, status=400)
            else:
                qs = qs.filter(date__gte=timezone.localdate())
            if request.query_params.get("status"):
                qs = qs.filter(status=request.query_params["status"])
            else:
                qs = qs.filter(status=CookingParty.Status.OPEN)
        return Response(CookingPartySerializer(
            qs.order_by("date", "start_time"), many=True,
                                               context={"request": request}).data)

    def post(self, request):
        fam, err = _require_family(request)
        if err:
            return err
        serializer = CookingPartySerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        program = None
        if request.data.get("program_slug"):
            program = get_object_or_404(Program, slug=request.data["program_slug"],
                                        is_active=True)
            if not can_access_program(request.user, program):
                return Response({"detail": "Not your program."}, status=403)
        if program is None:
            membership = fam.program_memberships.filter(
                status=ProgramMembership.Status.ACTIVE).first()
            program = membership.program if membership else get_default_program()
        # Hosting is a volunteer capability: explicit membership required
        # (a supervisor/coordinator who is not a volunteer cannot host
        # until they join as one).
        if not ProgramMembership.objects.filter(
                program=program, family=fam,
                status=ProgramMembership.Status.ACTIVE).exists():
            return Response(
                {"detail": "Join Annalakshmi as a volunteer first to "
                           "host a cooking party."}, status=403)
        party = serializer.save(host_family=fam, program=program)
        if party.shift_id and party.shift.is_linked:
            # Parties live on the primary Sunday.
            party.shift = services.primary_of(party.shift)
            party.total_meals = services.group_total_meals(party.shift)
            party.save(update_fields=["shift", "total_meals",
                                      "updated_at"])
        menu_ids = request.data.get("menu_item_ids") or []
        if menu_ids:
            party.menu_items.set(MenuItem.objects.filter(pk__in=menu_ids))
        return Response(CookingPartySerializer(party, context={"request": request}).data,
                        status=201)


class PartyJoinRequestView(APIView):
    serializer_class = JoinRequestSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request, party_id):
        fam, err = _require_family(request)
        if err:
            return err
        party = get_object_or_404(CookingParty, pk=party_id)
        party_program = party.program or (
            party.shift.shelter.program if party.shift_id else None)
        if party_program is not None and not can_access_program(
                request.user, party_program):
            from django.http import Http404

            raise Http404("Party not found.")
        if party_program is not None and not ProgramMembership.objects.filter(
                program=party_program, family=fam,
                status=ProgramMembership.Status.ACTIVE).exists():
            return Response(
                {"detail": "Join Annalakshmi as a volunteer first."},
                status=403)
        if party.host_family_id == fam.id:
            return Response({"detail": "You are the host of this party."}, status=400)
        # Idempotent re-ask: an existing pending request stands even
        # if the party has since filled.
        existing = JoinRequest.objects.filter(
            party=party, family=fam,
            status=JoinRequest.Status.PENDING).first()
        if existing is not None:
            return Response({**JoinRequestSerializer(existing).data,
                             "detail": "Request already sent. The host "
                                       "must accept before the address "
                                       "is shared."}, status=200)
        if party.date < timezone.localdate():
            return Response(
                {"detail": "That cooking party has already happened, "
                           "so it can no longer be joined.",
                 "code": "party_past"}, status=409)
        try:
            guest_count = int(request.data.get("guest_count") or 1)
        except (TypeError, ValueError):
            return Response({"detail": "guest_count must be a number."},
                            status=400)
        if guest_count < 1:
            return Response({"detail": "guest_count must be at least 1."},
                            status=400)
        if party.status == CookingParty.Status.FULL or (
                party.capacity_guests
                and party.accepted_guest_count + guest_count
                > party.capacity_guests):
            return Response(
                {"detail": "This cooking party is full. Try another "
                           "host family, or join the waitlist.",
                 "code": "party_full"}, status=409)
        if party.status not in [CookingParty.Status.OPEN]:
            return Response({"detail": "This party is not open for join requests."},
                            status=400)
        join, created = JoinRequest.objects.get_or_create(
            party=party, family=fam, status=JoinRequest.Status.PENDING,
            defaults={"guest_count": guest_count,
                      "message": request.data.get("message", "")})
        return Response({**JoinRequestSerializer(join).data,
                         "detail": "Request sent. The host must accept before the "
                                   "address is shared."},
                        status=201 if created else 200)


class JoinRequestActionView(APIView):
    serializer_class = JoinRequestSerializer  # for OpenAPI schema
    """Host accepts/declines. Accepting shares the address and, on the party
    date, joining counts as a service (recorded at accept time for the
    party date so awards/fairness see it; verified once date passes)."""

    permission_classes = [IsAuthenticated]
    action = None

    def post(self, request, join_id):
        fam, err = _require_family(request)
        if err:
            return err
        join = get_object_or_404(JoinRequest, pk=join_id, party__host_family=fam)
        try:
            services.respond_to_join_request(join, accept=self.action == "accept")
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        detail = ("Accepted. The party address is now visible to this family."
                  if self.action == "accept" else "Declined.")
        return Response({**JoinRequestSerializer(join).data, "detail": detail})


class MenuListView(APIView):
    """Shared library + this program's items.

    GET ?shift=<id> or ?program=<id|slug> scopes to that program
    (plus shared items). POST: any authenticated program member
    (organizer or volunteer/host) may add an item to their program
    library; it is immediately selectable for a Sunday.
    """
    serializer_class = MenuItemSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def _resolve_program(self, request, data):
        """(program, error_response)."""
        shift_id = data.get("shift_id") or data.get("shift")
        if shift_id:
            shift = Shift.objects.select_related("shelter__program").filter(
                pk=shift_id).first()
            if shift is None:
                return None, Response({"detail": "Sunday not found."}, status=404)
            return shift.shelter.program, None
        program_ref = data.get("program_id") or data.get("program")
        if program_ref:
            program = Program.objects.filter(pk=program_ref).first() \
                if len(str(program_ref)) == 36 else None
            program = program or Program.objects.filter(
                slug=program_ref).first()
            if program is None:
                return None, Response(
                    {"detail": "Program not found."}, status=404)
            return program, None
        ids = user_program_ids(request.user)
        if ids is None:  # global admin
            return get_default_program(), None
        if len(ids) == 1:
            return Program.objects.filter(pk__in=ids).first(), None
        return None, Response(
            {"detail": "Choose a program for this menu item."}, status=400)

    def get(self, request):
        from django.db.models import Q

        qs = MenuItem.objects.filter(is_active=True).select_related("program")
        program, err = self._resolve_program(request, request.query_params)
        if err and (request.query_params.get("shift")
                    or request.query_params.get("program")):
            return err
        if program is not None:
            if not can_access_program(request.user, program):
                return Response(
                    {"detail": "You are not part of this program."}, status=403)
            qs = qs.filter(Q(program__isnull=True) | Q(program=program))
        else:
            ids = user_program_ids(request.user)
            if ids is not None:
                qs = qs.filter(Q(program__isnull=True) | Q(program_id__in=ids))
        return Response(MenuItemSerializer(qs, many=True).data)

    def post(self, request):
        program, err = self._resolve_program(request, request.data)
        if err:
            return err
        roles = roles_for_program(request.user, program)["roles"]
        if not roles:
            return Response(
                {"detail": "Join Annalakshmi first, then you can add "
                           "menu items."}, status=403)
        data = {k: v for k, v in request.data.items()
                if k not in ("shift_id", "shift", "program_id", "program")}
        # A duplicate name resolves to the existing item even when
        # other fields (like serves) are missing.
        raw_name = " ".join(str(data.get("name") or "").split())
        if raw_name:
            from django.db.models import Q as _Q
            dup = MenuItem.objects.filter(
                _Q(program__isnull=True) | _Q(program=program),
                name__iexact=raw_name).first()
            if dup is not None:
                if not dup.is_active:
                    dup.is_active = True
                    dup.save(update_fields=["is_active", "updated_at"])
                return Response(
                    {"detail": f"“{dup.name}” is already in the menu "
                               "list, so we selected it for you.",
                     "code": "menu_item_exists",
                     "item": MenuItemSerializer(dup).data},
                    status=409)
        serializer = MenuItemSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data["name"]
        from django.db.models import Q

        existing = MenuItem.objects.filter(
            Q(program__isnull=True) | Q(program=program),
            name__iexact=name).first()
        if existing is not None:
            if not existing.is_active:
                existing.is_active = True
                existing.save(update_fields=["is_active", "updated_at"])
            return Response(
                {"detail": f"“{existing.name}” is already in the menu "
                           "library, so we selected it for you.",
                 "code": "menu_item_exists",
                 "item": MenuItemSerializer(existing).data},
                status=409)
        serializer.save(program=program)
        return Response(serializer.data, status=201)


class MyDeliveryRunsView(APIView):
    serializer_class = DeliveryRunSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        fam = get_user_family(request.user)
        if fam is None and not is_coordinator(request.user):
            return Response([])
        qs = DeliveryRun.objects.filter(
            shift__primary_shift__isnull=True).select_related(
            "shift", "shift__shelter", "shift__shelter__program", "family")
        if not is_coordinator(request.user):
            from django.db.models import Q
            qs = qs.filter(
                Q(family=fam)
                | Q(shift__offers__family=fam,
                    shift__offers__status="accepted",
                    shift__offers__role__in=["delivery",
                                             "cook_delivery"])).distinct()
        else:
            ids = user_program_ids(request.user)
            if ids is not None:
                qs = qs.filter(shift__shelter__program_id__in=ids)
        return Response(DeliveryRunSerializer(qs, many=True,
                                              context={"request": request}).data)


class DeliveryRunStatusView(APIView):
    serializer_class = DeliveryRunSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def patch(self, request, run_id):
        fam = get_user_family(request.user)
        qs = DeliveryRun.objects.select_related("shift__shelter__program")
        if is_coordinator(request.user):
            ids = user_program_ids(request.user)
            if ids is not None:
                qs = qs.filter(shift__shelter__program_id__in=ids)
        else:
            # The delivery-slot family may update the run even when
            # the run row still names the cook family.
            from django.db.models import Q
            qs = qs.filter(
                Q(family=fam)
                | Q(shift__offers__family=fam,
                    shift__offers__status="accepted",
                    shift__offers__role__in=["delivery",
                                             "cook_delivery"])).distinct()
        run = get_object_or_404(qs, pk=run_id)
        new_status = request.data.get("status")
        if new_status not in DeliveryRun.Status.values:
            return Response({"detail": f"status must be one of {DeliveryRun.Status.values}."},
                            status=400)
        if run.status == DeliveryRun.Status.DELIVERED and \
                new_status != DeliveryRun.Status.DELIVERED:
            return Response(
                {"detail": "This delivery is already marked delivered."},
                status=400)
        if new_status == DeliveryRun.Status.DELIVERED:
            services.complete_delivery(run, meals=request.data.get("meals_delivered"))
        else:
            run.status = new_status
            for field in ["driver_name", "meals_delivered", "notes"]:
                if field in request.data:
                    setattr(run, field, request.data[field])
            if new_status == DeliveryRun.Status.EN_ROUTE and not run.pickup_time:
                run.pickup_time = timezone.now()
            run.save()
        return Response(DeliveryRunSerializer(run, context={"request": request}).data)


class PhotoCreateView(APIView):
    """POST photos/ (multipart image or image_url; party/shift/run link)
    and GET photos/?party=&shift=&delivery_run= (program-scoped,
    consent-confirmed photos, plus own uploads)."""
    serializer_class = PhotoSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        serializer = PhotoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        shift = serializer.validated_data.get("shift")
        party = serializer.validated_data.get("party")
        run = serializer.validated_data.get("delivery_run")
        if run is not None and shift is None:
            shift = run.shift
        if shift is not None:
            # Pics live on the primary Sunday.
            shift = services.primary_of(shift)
            serializer.validated_data["shift"] = shift
        if party is not None and party.shift_id:
            serializer.validated_data["shift"] = services.primary_of(
                party.shift)
        program = (shift.shelter.program if shift else
                   party.program if party else None)
        if program is not None and not can_access_program(request.user, program):
            return Response({"detail": "Not your program."}, status=403)
        if not serializer.validated_data.get("consent_confirmed"):
            return Response({"detail": "Confirm everyone pictured consented "
                                       "(consent_confirmed=true)."}, status=400)
        photo = serializer.save(uploaded_by=request.user)
        return Response(PhotoSerializer(
            photo, context={"request": request}).data, status=201)


    def get(self, request):
        from django.db.models import Q

        from .models import Photo

        qs = Photo.objects.select_related(
            "shift__shelter__program", "party__program",
            "delivery_run__shift__shelter__program")
        ids = user_program_ids(request.user)
        if ids is not None:
            qs = qs.filter(
                Q(shift__shelter__program_id__in=ids)
                | Q(party__program_id__in=ids)
                | Q(delivery_run__shift__shelter__program_id__in=ids)
                | Q(uploaded_by=request.user))
        for param in ("party", "delivery_run"):
            if request.query_params.get(param):
                qs = qs.filter(**{f"{param}_id": request.query_params[param]})
        if request.query_params.get("shift"):
            # Any grouped shift id finds the primary's pics.
            qs = qs.filter(
                Q(shift_id=request.query_params["shift"])
                | Q(shift__primary_shift_id=request.query_params["shift"])
                | Q(shift__linked_shifts__id=
                    request.query_params["shift"])).distinct()
        qs = qs.filter(Q(consent_confirmed=True)
                       | Q(uploaded_by=request.user))
        return Response(PhotoSerializer(
            qs[:200], many=True, context={"request": request}).data)


class SundayHostSubmitView(APIView):
    """GET shifts/<id>/host-submit/ — prefill for the form
    (attendees from the cook-together party, meal from the menu,
    meals from delivery/target; see services.host_submit_prefill).
    POST — host family (or organizer) confirms pics already
    uploaded + attendees/meal/meals. Waiting -> Ready for post.
    Same permission for both: host family or program organizer."""
    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _shift_or_error(self, request, shift_id):
        shift = get_object_or_404(
            Shift.objects.select_related("shelter__program")
            .prefetch_related("offers__family", "photos", "menu_items",
                              "parties__menu_items",
                              "parties__join_requests__family"),
            pk=shift_id)
        shift = services.primary_of(shift)
        fam = get_user_family(request.user)
        cook = services.slot_family(shift, "cook")
        is_host = bool(fam and cook and fam.id == cook.id)
        if not is_host and not can_coordinate_program(
                request.user, shift.shelter.program):
            return None, Response(
                {"detail": "Only the host family can do this."}, status=403)
        return shift, None

    def get(self, request, shift_id):
        shift, err = self._shift_or_error(request, shift_id)
        if err:
            return err
        return Response(services.host_submit_prefill(shift))

    def post(self, request, shift_id):
        shift, err = self._shift_or_error(request, shift_id)
        if err:
            return err
        # Optional pics in same request (multipart image files).
        from .models import Photo
        consent = str(request.data.get("consent_confirmed", "")).lower() in (
            "true", "1", "yes")
        for image in request.FILES.getlist("image"):
            if not consent:
                return Response(
                    {"detail": "Confirm everyone pictured consented."},
                    status=400)
            Photo.objects.create(
                uploaded_by=request.user, shift=shift, image=image,
                consent_confirmed=True)
        try:
            services.submit_host_details(
                shift, request.user,
                attendees=request.data.get("attendees", ""),
                meal=request.data.get("meal", ""),
                meals_count=request.data.get("meals_count"),
                family_name=request.data.get("family_name", ""))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(ShiftSerializer(
            shift, context={"request": request}).data)


class SundayPostView(APIView):
    """GET shifts/<id>/post/ caption+pics; POST confirms posted.
    Ready for post -> Completed. Organizer only."""
    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def _shift(self, request, shift_id):
        shift = get_object_or_404(
            Shift.objects.select_related("shelter__program")
            .prefetch_related("offers__family", "photos"), pk=shift_id)
        shift = services.primary_of(shift)
        if not can_coordinate_program(request.user, shift.shelter.program):
            return None, Response({"detail": "Organizer access required."},
                                  status=403)
        return shift, None

    def get(self, request, shift_id):
        shift, err = self._shift(request, shift_id)
        if err:
            return err
        return Response({
            "shift": ShiftSerializer(shift, context={"request": request}).data,
            "caption": services.sunday_post_caption(
                shift,
                family_name=request.query_params.get("family_name", "")),
            "needs_family_name": services._placeholder_family(shift),
            "photos": PhotoSerializer(shift.photos.all(), many=True).data,
        })

    def post(self, request, shift_id):
        shift, err = self._shift(request, shift_id)
        if err:
            return err
        if request.data.get("action") == "mark_ready_without_pics":
            try:
                services.mark_ready_without_pics(
                    shift, request.user,
                    reason=request.data.get("reason", ""),
                    family_name=request.data.get("family_name", ""))
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=400)
            return Response(ShiftSerializer(
                shift, context={"request": request}).data)
        try:
            services.confirm_sunday_posted(
                shift, request.user,
                family_name=request.data.get("family_name", ""))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(ShiftSerializer(
            shift, context={"request": request}).data)


class SundayMenuView(APIView):
    """POST shifts/<id>/menu/ {menu_item_ids:[], custom_menu?:str}
    Host family or organizer selects Sunday menu; invite card syncs.
    Custom/restaurant text creates/reuses a library item."""
    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = get_object_or_404(
            Shift.objects.select_related("shelter__program")
            .prefetch_related("offers__family", "menu_items", "parties"),
            pk=shift_id)
        # Menu lives on the primary Sunday.
        shift = services.primary_of(shift)
        fam = get_user_family(request.user)
        cook = services.slot_family(shift, "cook")
        is_host = bool(fam and cook and fam.id == cook.id)
        if not is_host and not can_coordinate_program(
                request.user, shift.shelter.program):
            return Response(
                {"detail": "Only the host family or an organizer can "
                           "choose the menu for this Sunday."}, status=403)
        if shift.lifecycle_stage in ("completed", "cancelled"):
            return Response({"detail": "This Sunday is already completed."},
                            status=400)
        if cook is None:
            return Response(
                {"detail": "Assign a host family first, then choose "
                           "the menu together."}, status=409)
        if shift.date < timezone.localdate():
            return Response(
                {"detail": "That Sunday has passed; confirm the meal "
                           "prepared instead of choosing a menu."},
                status=409)
        ids = request.data.get("menu_item_ids") or []
        if not isinstance(ids, list):
            return Response({"detail": "menu_item_ids must be a list."},
                            status=400)
        from django.db.models import Q

        items = list(MenuItem.objects.filter(
            Q(program__isnull=True) | Q(program=shift.shelter.program),
            pk__in=ids, is_active=True))
        if len(items) != len(set(str(i) for i in ids)):
            return Response({"detail": "One menu item was not found."},
                            status=400)
        custom = str(request.data.get("custom_menu") or "").strip()
        if custom:
            item = MenuItem.objects.filter(
                Q(program__isnull=True) | Q(program=shift.shelter.program),
                name__iexact=custom[:160]).first()
            if item is None:
                try:
                    custom_serves = int(request.data.get("custom_serves"))
                except (TypeError, ValueError):
                    return Response(
                        {"detail": "How many meals does one batch of "
                                   "your menu serve? custom_serves is "
                                   "required."}, status=400)
                if custom_serves < 1 or custom_serves > 1000:
                    return Response(
                        {"detail": "custom_serves must be between 1 "
                                   "and 1000."}, status=400)
                item = MenuItem.objects.create(
                    program=shift.shelter.program, name=custom[:160],
                    category=MenuItem.Category.CUSTOM, serves=custom_serves,
                    description="Host-chosen menu / restaurant order.")
            if item not in items:
                items.append(item)
        if not items:
            return Response(
                {"detail": "Pick at least one menu item, or write your own menu."},
                status=400)
        shift.menu_items.set(items)
        services._sync_party(shift)
        return Response(ShiftSerializer(
            shift, context={"request": request}).data)



class SundaySuppliesView(APIView):
    """POST shifts/<id>/supplies/ {key, checked}
    Host family or organizer ticks a supplies-checklist line; the
    checkoff persists on the primary Sunday."""
    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = get_object_or_404(
            Shift.objects.select_related("shelter__program")
            .prefetch_related("offers__family", "menu_items"),
            pk=shift_id)
        shift = services.primary_of(shift)
        fam = get_user_family(request.user)
        cook = services.slot_family(shift, "cook")
        is_host = bool(fam and cook and fam.id == cook.id)
        if not is_host and not can_coordinate_program(
                request.user, shift.shelter.program):
            return Response(
                {"detail": "Only the host family or an organizer can "
                           "tick the supplies list."}, status=403)
        if shift.date < timezone.localdate():
            return Response(
                {"detail": "That Sunday has passed."}, status=409)
        key = str(request.data.get("key") or "")
        valid = {line["key"] for line in services.supplies_checklist(shift)}
        if key not in valid:
            return Response({"detail": "That supplies line is not on "
                                       "this Sunday's list."}, status=400)
        checks = dict(shift.supply_checks or {})
        if request.data.get("checked"):
            checks[key] = True
        else:
            checks.pop(key, None)
        shift.supply_checks = checks
        shift.save(update_fields=["supply_checks", "updated_at"])
        return Response(ShiftSerializer(
            shift, context={"request": request}).data)


class ShiftUnlinkView(APIView):
    """POST shifts/<id>/unlink/ {note?} — host family or organizer
    removes one shelter from a grouped Sunday (the host cannot cook
    that much): a linked shelter, or the primary itself. The removed
    Sunday returns to Needs a family and organizers are notified
    (the host too, when an organizer removed). Removing the primary
    promotes the first linked Sunday to primary — it inherits the
    party, delivery run, menu, pics and host details — and the
    remaining linked shelters carry on with the smaller total.
    Solo or already-delivered Sundays: 409. Another program: 404."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = get_object_or_404(
            Shift.objects.select_related("shelter__program")
            .prefetch_related("offers__family"),
            pk=shift_id)
        if not can_access_program(request.user, shift.shelter.program):
            return Response({"detail": "Shift not found."}, status=404)
        primary = services.primary_of(shift)
        fam = get_user_family(request.user)
        cook = services.slot_family(primary, "cook")
        is_host = bool(fam and cook and fam.id == cook.id)
        # Organizer: coordinator of the removed or primary shelter,
        # or of the shelter that would be promoted (first linked),
        # plus supervisors/admins via can_coordinate_shelter.
        shelters = [shift.shelter, primary.shelter]
        linked = services.linked_shifts(primary)
        if linked:
            shelters.append(linked[0].shelter)
        is_organizer = any(
            can_coordinate_shelter(request.user, shelter)
            for shelter in shelters)
        if not is_host and not is_organizer:
            return Response(
                {"detail": "Only the host family or an organizer can "
                           "remove a shelter from this grouped Sunday."},
                status=403)
        try:
            summary = services.unlink_linked_shift(
                shift, actor=request.user,
                note=str(request.data.get("note") or ""))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        # After a primary removal the group's primary is the
        # promoted Sunday, not the removed one.
        new_primary = Shift.objects.select_related(
            "shelter__program").get(pk=summary["primary_shift_id"])
        shift.refresh_from_db()
        if summary["was_primary"]:
            detail = (
                f"{summary['unlinked_shelter_name']} removed "
                f"({summary['meals_removed']} meals removed). It now "
                f"needs a family; {summary['promoted_shelter_name']} "
                f"is now the main shelter and the new total to cook "
                f"is {summary['new_total_meals']} meals.")
        else:
            detail = (
                f"{summary['unlinked_shelter_name']} unlinked "
                f"({summary['meals_removed']} meals removed). It now "
                f"needs a family; new total to cook is "
                f"{summary['new_total_meals']} meals.")
        return Response({
            **summary,
            "detail": detail,
            "shift": ShiftSerializer(
                new_primary, context={"request": request}).data,
            "unlinked_shift": ShiftSerializer(
                shift, context={"request": request}).data,
        })



class PhotoDetailView(APIView):
    """DELETE photos/{id}/ — uploader, host family, or organizer."""
    permission_classes = [IsAuthenticated]

    def delete(self, request, photo_id):
        from .models import Photo
        photo = get_object_or_404(
            Photo.objects.select_related(
                "shift__shelter__program", "party__program",
                "party__host_family"), pk=photo_id)
        allowed = PhotoSerializer(
            photo, context={"request": request}).data["can_delete"]
        if not allowed:
            return Response(
                {"detail": "Only the person who uploaded this pic, "
                           "the host family, or an organizer can "
                           "delete it."}, status=403)
        photo.delete()
        return Response(status=204)


class JoinRequestWithdrawView(APIView):
    """POST join-requests/{id}/withdraw/ — guest family cancels its
    own ask (pending or accepted); the host is notified."""
    serializer_class = JoinRequestSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, join_id):
        fam, err = _require_family(request)
        if err:
            return err
        join = get_object_or_404(
            JoinRequest.objects.select_related(
                "party__host_family", "family"), pk=join_id, family=fam)
        try:
            services.withdraw_join_request(join)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({**JoinRequestSerializer(join).data,
                         "detail": "Ask withdrawn. The host family "
                                   "has been told."})


class OrganizerOfferActionView(APIView):
    """POST offers/{id}/nudge|withdraw/ — organizer for the shelter."""
    serializer_class = ShiftOfferSerializer
    permission_classes = [IsAuthenticated]
    action = None  # nudge | withdraw

    def post(self, request, offer_id):
        offer = get_object_or_404(
            ShiftOffer.objects.select_related(
                "shift__shelter__program", "family"), pk=offer_id)
        if not can_coordinate_shelter(request.user, offer.shift.shelter):
            return Response({"detail": "Organizer access required."},
                            status=403)
        try:
            if self.action == "withdraw":
                services.withdraw_offer(offer)
                detail = "Offer withdrawn. The family has been told."
            else:
                log = services.nudge_offer(offer)
                blocked = (log is not None
                           and log.status == "blocked")
                detail = ("Could not message this family: "
                          f"{log.error}." if blocked else
                          "Reminder sent to the family.")
                return Response({
                    **ShiftOfferSerializer(
                        offer, context={"request": request}).data,
                    "detail": detail,
                    "blocked_reason": log.error if blocked else None})
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({
            **ShiftOfferSerializer(
                offer, context={"request": request}).data,
            "detail": detail})


class WaitlistOfferNextView(APIView):
    """POST waitlist/{id}/offer-next/ — organizer offers the soonest
    open Sunday (entry's shelter, else any in the program) to this
    waiting family. Policy-checked message like every offer."""
    serializer_class = WaitlistEntrySerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, entry_id):
        entry = get_object_or_404(
            WaitlistEntry.objects.select_related(
                "family", "shelter", "program"), pk=entry_id)
        program = entry.program or (
            entry.shelter.program if entry.shelter_id else None)
        if program is None or not can_coordinate_program(
                request.user, program):
            return Response({"detail": "Organizer access required."},
                            status=403)
        if entry.status != WaitlistEntry.Status.WAITING:
            return Response(
                {"detail": "This waitlist entry is no longer waiting."},
                status=400)
        qs = Shift.objects.filter(
            shelter__program=program, status=Shift.Status.OPEN,
            primary_shift__isnull=True, date__gte=timezone.localdate())
        if entry.shelter_id:
            qs = qs.filter(shelter=entry.shelter)
        shift = qs.order_by("date").first()
        if shift is None:
            return Response(
                {"detail": "No open Sunday to offer right now."},
                status=409)
        offer, created = ShiftOffer.objects.get_or_create(
            shift=shift, family=entry.family,
            role=ShiftOffer.Role.COOK_DELIVERY,
            defaults={"status": ShiftOffer.Status.OFFERED})
        if offer.status != ShiftOffer.Status.OFFERED:
            offer.status = ShiftOffer.Status.OFFERED
            offer.save(update_fields=["status", "updated_at"])
        shift.status = Shift.Status.OFFERED
        shift.save(update_fields=["status", "updated_at"])
        entry.status = WaitlistEntry.Status.OFFERED
        entry.save(update_fields=["status", "updated_at"])
        from django.conf import settings as dj_settings
        log = services._notify_family(
            entry.family, dj_settings.WHATSAPP_OFFER_TEMPLATE,
            f"Namaste {entry.family.name}! A Sunday opened up at "
            f"{shift.shelter.name} on {shift.date:%b %d}. Reply YES "
            "to accept or NO and we will suggest other Sundays.",
            reference_id=offer.id, program=program,
            template_kind="offer", shift=shift)
        blocked = log is not None and log.status == "blocked"
        return Response({
            "entry": WaitlistEntrySerializer(
                entry, context={"request": request}).data,
            "offer": ShiftOfferSerializer(
                offer, context={"request": request}).data,
            "detail": (f"Offered {shift.shelter.name} on "
                       f"{shift.date:%b %d} to {entry.family.name}."
                       + (" Message blocked: " + log.error + "."
                          if blocked else "")),
            "blocked_reason": log.error if blocked else None})
