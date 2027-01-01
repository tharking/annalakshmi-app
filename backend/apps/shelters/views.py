from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import is_coordinator
from apps.programs.models import Program, get_default_program
from apps.programs.permissions import (
    can_access_program,
    can_manage_program,
    user_program_ids,
)

from .models import Shelter
from .serializers import PublicShelterSerializer, ShelterSerializer


def _requested_program(request):
    slug = request.query_params.get("program") or request.data.get("program_slug") \
        if hasattr(request, "data") else request.query_params.get("program")
    if slug:
        return get_object_or_404(Program, slug=slug, is_active=True)
    return None


class ShelterListCreateView(APIView):
    serializer_class = ShelterSerializer  # for OpenAPI schema
    """GET shelters/?program={slug} (scoped to caller's programs;
    anonymous sees the default program, or the requested program's
    public list for signup links). POST adds a shelter to a program
    the caller supervises/coordinates (admin: any)."""

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [IsAuthenticated()]

    @extend_schema(operation_id="shelters_list")
    def get(self, request):
        include_inactive = str(request.query_params.get(
            "include_inactive", "")).lower() in ("true", "1", "yes")
        shelters = Shelter.objects.select_related("program")
        if not (include_inactive and is_coordinator(request.user)):
            shelters = shelters.filter(is_active=True)
        program = _requested_program(request)
        if program is not None:
            shelters = shelters.filter(program=program)
        else:
            ids = user_program_ids(request.user)
            if ids is not None:
                shelters = shelters.filter(program_id__in=ids)
        serializer = (ShelterSerializer if is_coordinator(request.user)
                      else PublicShelterSerializer)
        rows = list(shelters)
        # Bulk volunteer counts; serializer hides (null) every
        # shelter that is not the caller's own (see
        # VolunteerCountMixin own/hidden rule).
        from django.db.models import Count, Q

        from apps.core.test_families import show_test_data

        count_filter = Q(volunteer_mappings__is_active=True,
                         volunteer_mappings__eligible=True)
        if not show_test_data(request):
            count_filter &= Q(
                volunteer_mappings__family__is_demo=False)
        counts = {row["id"]: row["n"] for row in Shelter.objects.filter(
            id__in=[r.id for r in rows]).annotate(n=Count(
                "volunteer_mappings",
                filter=count_filter)).values("id", "n")}
        return Response(serializer(
            rows, many=True,
            context={"request": request, "volunteer_counts": counts}).data)

    def post(self, request):
        data = dict(request.data)
        program = None
        if data.get("program_slug"):
            program = get_object_or_404(Program, slug=data.pop("program_slug"),
                                        is_active=True)
            data["program"] = str(program.id)
        elif data.get("program"):
            program = get_object_or_404(Program, pk=data["program"])
        else:
            program = get_default_program()
            data["program"] = str(program.id)
        # Kamal role model: adding shelters is a Supervisor duty;
        # shelter coordinators run their own shelter, not the program.
        if not can_manage_program(request.user, program):
            return Response(
                {"detail": "Only an organizer with setup access can add a "
                           "shelter to this program."},
                status=403)
        serializer = ShelterSerializer(
            data=data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        shelter = serializer.save()
        # A new shelter is granted to every current organizer of
        # the program (setup-access organizers + shelter
        # organizers), so nobody new is created and no current
        # organizer is locked out of the new shelter.
        from apps.programs.models import ProgramSupervisor

        from .models import CoordinatorAssignment
        organizer_ids = set(ProgramSupervisor.objects.filter(
            program=program, is_active=True).values_list(
                "user_id", flat=True))
        organizer_ids |= set(CoordinatorAssignment.objects.filter(
            shelter__program=program, is_active=True).values_list(
                "user_id", flat=True))
        for user_id in organizer_ids:
            CoordinatorAssignment.objects.update_or_create(
                user_id=user_id, shelter=shelter,
                defaults={"is_active": True})
        # Nearby auto-attach: families actively serving shelters
        # within 10 miles are mapped to the new shelter too
        # (sticky leaves respected; no coordinates = nobody, and
        # coordinates_missing flags it for the organizer).
        from .nearby import attach_families_to_shelter

        added = attach_families_to_shelter(shelter, actor=request.user)
        data = serializer.data
        data["nearby_families_added"] = len(added)
        data["nearby_families_added_names"] = [f.name for f in added]
        return Response(data, status=status.HTTP_201_CREATED)


class ShelterDetailView(APIView):
    serializer_class = ShelterSerializer  # for OpenAPI schema

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [IsAuthenticated()]

    @extend_schema(operation_id="shelters_retrieve")
    def get(self, request, shelter_id):
        shelter = get_object_or_404(
            Shelter.objects.select_related("program"), pk=shelter_id)
        public_signup = (not request.user.is_authenticated
                         and request.query_params.get("program")
                         == shelter.program.slug)
        if not can_access_program(request.user, shelter.program) \
                and not public_signup:
            raise Http404("Shelter not found.")
        serializer = (ShelterSerializer
                      if is_coordinator(request.user, shelter=shelter)
                      else PublicShelterSerializer)
        return Response(serializer(
            shelter, context={"request": request}).data)


    def patch(self, request, shelter_id):
        """Supervisor/admin edits a shelter in their program."""
        shelter = get_object_or_404(
            Shelter.objects.select_related("program"), pk=shelter_id)
        if not can_access_program(request.user, shelter.program):
            raise Http404("Shelter not found.")
        if not can_manage_program(request.user, shelter.program):
            return Response(
                {"detail": "Only an organizer with setup access can edit shelters."},
                status=403)
        data = {k: v for k, v in request.data.items()
                if k not in ("program", "program_slug", "slug")}
        was_active = shelter.is_active
        old_coords = (shelter.latitude, shelter.longitude)
        serializer = ShelterSerializer(
            shelter, data=data, partial=True,
            context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        shelter.refresh_from_db()
        # Re-run nearby auto-attach when the shelter reopens or
        # its coordinates change (including first coordinates
        # added): families serving shelters within 10 miles join
        # this shelter's roster, sticky leaves respected.
        added = []
        if shelter.is_active and (
                not was_active
                or (shelter.latitude, shelter.longitude) != old_coords):
            from .nearby import attach_families_to_shelter

            added = attach_families_to_shelter(
                shelter, actor=request.user)
        data = serializer.data
        data["nearby_families_added"] = len(added)
        data["nearby_families_added_names"] = [f.name for f in added]
        return Response(data)
