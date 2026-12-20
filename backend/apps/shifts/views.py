from datetime import date as date_cls

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family, is_coordinator
from apps.shelters.models import Shelter

from . import services
from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    MenuItem,
    ServiceRecord,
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
                       "coordinator to add you."}, status=400)
    return fam, None


class ShiftListView(APIView):
    serializer_class = ShiftSerializer  # for OpenAPI schema
    """GET shifts/?shelter={id}&from=YYYY-MM-DD&to=YYYY-MM-DD"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = Shift.objects.select_related("shelter").prefetch_related("offers__family")
        if request.query_params.get("shelter"):
            qs = qs.filter(shelter_id=request.query_params["shelter"])
        for param, lookup in [("from", "date__gte"), ("to", "date__lte")]:
            value = request.query_params.get(param)
            if value:
                try:
                    qs = qs.filter(**{lookup: date_cls.fromisoformat(value)})
                except ValueError:
                    return Response({"detail": f"'{param}' must be YYYY-MM-DD."}, status=400)
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        return Response(ShiftSerializer(qs[:200], many=True,
                                        context={"request": request}).data)


class ShiftGenerateView(APIView):
    serializer_class = ShiftSerializer  # for OpenAPI schema
    """POST shifts/generate/ {shelter_id?, weeks?} — coordinator/admin.

    No shelter_id = generate Sunday shifts for every active shelter, then
    offer the soonest open shift per shelter to the fairest-ranked family.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        weeks = int(request.data.get("weeks") or 12)
        shelter_id = request.data.get("shelter_id") or request.data.get("shelter")
        shelters = ([get_object_or_404(Shelter, pk=shelter_id)] if shelter_id
                    else list(Shelter.objects.filter(is_active=True)))
        created, offers = [], []
        for shelter in shelters:
            created += services.generate_shifts(shelter, weeks=weeks)
            soonest_open = (Shift.objects.filter(shelter=shelter, status=Shift.Status.OPEN,
                                                 date__gte=timezone.localdate())
                            .order_by("date").first())
            if soonest_open and request.data.get("offer_next", True):
                offer = services.offer_shift_to_next_family(soonest_open)
                if offer:
                    offers.append(offer)
        return Response({
            "created_shifts": ShiftSerializer(created, many=True).data,
            "created_count": len(created),
            "offers": ShiftOfferSerializer(offers, many=True).data,
        }, status=status.HTTP_201_CREATED)


class MyOffersView(APIView):
    serializer_class = ShiftOfferSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        fam, err = _require_family(request)
        if err:
            return Response([])  # solo user: no offers, not an error
        offers = (ShiftOffer.objects.filter(family=fam)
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
            if offer.status != ShiftOffer.Status.OFFERED:
                return Response({"detail": "This offer is no longer open."}, status=400)
            services.accept_offer(offer)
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
            shift = get_object_or_404(Shift, pk=shift_id)
            if shift.status != Shift.Status.OPEN:
                return Response({"detail": "That Sunday is no longer open."}, status=400)
            new_offer, _ = ShiftOffer.objects.get_or_create(
                shift=shift, family=fam,
                defaults={"status": ShiftOffer.Status.OFFERED})
            if new_offer.status != ShiftOffer.Status.OFFERED:
                new_offer.status = ShiftOffer.Status.OFFERED
                new_offer.save(update_fields=["status", "updated_at"])
            services.accept_offer(new_offer)
            return Response(ShiftOfferSerializer(new_offer,
                                                 context={"request": request}).data)
        if self.action == "replacement":
            if offer.status != ShiftOffer.Status.ACCEPTED:
                return Response({"detail": "Only an accepted shift needs a replacement."},
                                status=400)
            services.request_replacement(offer)
            return Response({"detail": "Replacement requested. The shift has been "
                                       "offered to the next family."})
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
        elif is_coordinator(request.user):
            qs = WaitlistEntry.objects.all()
        elif fam is not None:
            qs = WaitlistEntry.objects.filter(family=fam)
        else:
            qs = WaitlistEntry.objects.none()
        return Response(WaitlistEntrySerializer(qs.select_related("family"), many=True).data)

    def post(self, request):
        fam, err = _require_family(request)
        if err:
            return err
        serializer = WaitlistEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry, created = WaitlistEntry.objects.get_or_create(
            family=fam, shelter=serializer.validated_data.get("shelter"),
            status=WaitlistEntry.Status.WAITING,
            defaults={"preferred_from": serializer.validated_data.get("preferred_from"),
                      "source": request.data.get("source", "app"),
                      "notes": serializer.validated_data.get("notes", "")})
        return Response(WaitlistEntrySerializer(entry).data,
                        status=201 if created else 200)


class PartyListCreateView(APIView):
    serializer_class = CookingPartySerializer  # for OpenAPI schema
    """GET/POST parties/ — cooking parties. Address hidden until accepted."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = CookingParty.objects.select_related("host_family").prefetch_related(
            "menu_items", "join_requests")
        if request.query_params.get("from"):
            qs = qs.filter(date__gte=request.query_params["from"])
        return Response(CookingPartySerializer(qs, many=True,
                                               context={"request": request}).data)

    def post(self, request):
        fam, err = _require_family(request)
        if err:
            return err
        serializer = CookingPartySerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        party = serializer.save(host_family=fam)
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
        if party.host_family_id == fam.id:
            return Response({"detail": "You are the host of this party."}, status=400)
        if party.status not in [CookingParty.Status.OPEN]:
            return Response({"detail": "This party is not open for join requests."},
                            status=400)
        join, created = JoinRequest.objects.get_or_create(
            party=party, family=fam, status=JoinRequest.Status.PENDING,
            defaults={"guest_count": int(request.data.get("guest_count") or 1),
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
        if join.status != JoinRequest.Status.PENDING:
            return Response({"detail": "This request was already answered."}, status=400)
        join.responded_at = timezone.now()
        if self.action == "accept":
            join.status = JoinRequest.Status.ACCEPTED
            join.save(update_fields=["status", "responded_at", "updated_at"])
            ServiceRecord.objects.get_or_create(
                family=join.family, shelter=join.party.shift.shelter if join.party.shift else None,
                service_date=join.party.date, kind=ServiceRecord.Kind.COOKING_PARTY_JOIN,
                defaults={"party": join.party, "source": "cooking_party"})
            detail = "Accepted. The party address is now visible to this family."
        else:
            join.status = JoinRequest.Status.DECLINED
            join.save(update_fields=["status", "responded_at", "updated_at"])
            detail = "Declined."
        return Response({**JoinRequestSerializer(join).data, "detail": detail})


class MenuListView(APIView):
    serializer_class = MenuItemSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(MenuItemSerializer(
            MenuItem.objects.filter(is_active=True), many=True).data)

    def post(self, request):
        if not is_coordinator(request.user):
            return Response({"detail": "Only a coordinator can add menu items."}, status=403)
        serializer = MenuItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=201)


class MyDeliveryRunsView(APIView):
    serializer_class = DeliveryRunSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        fam = get_user_family(request.user)
        if fam is None and not is_coordinator(request.user):
            return Response([])
        qs = DeliveryRun.objects.select_related("shift", "shift__shelter", "family")
        if not is_coordinator(request.user):
            qs = qs.filter(family=fam)
        return Response(DeliveryRunSerializer(qs, many=True,
                                              context={"request": request}).data)


class DeliveryRunStatusView(APIView):
    serializer_class = DeliveryRunSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def patch(self, request, run_id):
        fam = get_user_family(request.user)
        qs = DeliveryRun.objects.all() if is_coordinator(request.user) \
            else DeliveryRun.objects.filter(family=fam)
        run = get_object_or_404(qs, pk=run_id)
        new_status = request.data.get("status")
        if new_status not in DeliveryRun.Status.values:
            return Response({"detail": f"status must be one of {DeliveryRun.Status.values}."},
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
    serializer_class = PhotoSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        serializer = PhotoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data.get("consent_confirmed"):
            return Response({"detail": "Confirm everyone pictured consented "
                                       "(consent_confirmed=true)."}, status=400)
        serializer.save(uploaded_by=request.user)
        return Response(serializer.data, status=201)
