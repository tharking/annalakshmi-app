"""Shelter volunteer mapping, self join/leave, and shelter menus.

Permission shape (program-first):
- Mapping list/add/edit/remove: coordinator of THIS shelter, program
  supervisor, or global admin. A coordinator of another shelter gets
  403 (same program) / 404 (other program, invisible).
- Join/leave: a volunteer family that belongs to the shelter's
  program joins/leaves its own mapping.
- Shelter menus: program members read the selection; only the
  shelter's coordinator (or supervisor/admin) changes it.
"""
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.families.models import Family
from apps.programs.models import ProgramMembership
from apps.programs.permissions import (
    can_access_program,
    can_coordinate_shelter,
    can_manage_program,
    is_global_admin,
)

from .models import Shelter, ShelterVolunteer
from .serializers import MyShelterMappingSerializer, ShelterVolunteerSerializer


def shelter_or_404(request, shelter_id):
    shelter = get_object_or_404(
        Shelter.objects.select_related("program"), pk=shelter_id)
    if not can_access_program(request.user, shelter.program):
        raise Http404("Shelter not found.")
    return shelter


def require_coordinator(request, shelter):
    if not can_coordinate_shelter(request.user, shelter):
        return Response(
            {"detail": "Only an organizer for this shelter can do that."}, status=403)
    return None


def _clear_main_shelter_if(family, shelter):
    """Clear the organizer-set main shelter only when it is this
    shelter (leaving/removing a non-main shelter never touches it).
    Returns True when the stored main shelter was cleared."""
    if family.preferred_shelter_id == shelter.id:
        family.preferred_shelter = None
        family.save(update_fields=["preferred_shelter", "updated_at"])
        return True
    return False


def _family_in_program(family_id, program):
    return Family.objects.filter(
        pk=family_id, program_memberships__program=program,
        program_memberships__status=ProgramMembership.Status.ACTIVE,
        is_active=True).distinct().first()


class ShelterVolunteersView(APIView):
    serializer_class = ShelterVolunteerSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, shelter_id):
        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return err
        qs = shelter.volunteer_mappings.select_related(
            "family", "family__preferred_shelter", "shelter",
        ).prefetch_related("family__members")
        if request.query_params.get("active", "true") != "false":
            qs = qs.filter(is_active=True)
        rows = list(qs)
        from apps.shifts.fairness import fairness_for_families

        context = {"request": request, "fairness_by_family":
                   fairness_for_families([r.family for r in rows],
                                         shelter=shelter)}
        return Response(ShelterVolunteerSerializer(
            rows, many=True, context=context).data)

    def post(self, request, shelter_id):
        """Coordinator/supervisor maps a program family to the shelter."""
        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return err
        family = _family_in_program(request.data.get("family_id"),
                                    shelter.program)
        if family is None:
            return Response(
                {"detail": "family_id must be an active member family of "
                           "this program."}, status=400)
        source = (ShelterVolunteer.Source.SUPERVISOR
                  if can_manage_program(request.user, shelter.program)
                  and not is_global_admin(request.user)
                  else ShelterVolunteer.Source.COORDINATOR)
        mapping, created = ShelterVolunteer.objects.update_or_create(
            shelter=shelter, family=family,
            defaults={"is_active": True, "source": source,
                      "added_by": request.user,
                      "eligible": bool(request.data.get("eligible", True)),
                      "preferred": bool(request.data.get("preferred", False)),
                      "notes": request.data.get("notes", "")})
        return Response(ShelterVolunteerSerializer(mapping).data,
                        status=201 if created else 200)


class ShelterVolunteerDetailView(APIView):
    serializer_class = ShelterVolunteerSerializer
    permission_classes = [IsAuthenticated]

    def _mapping(self, request, shelter_id, family_id):
        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return None, err
        mapping = get_object_or_404(ShelterVolunteer, shelter=shelter,
                                    family_id=family_id)
        return mapping, None

    def patch(self, request, shelter_id, family_id):
        mapping, err = self._mapping(request, shelter_id, family_id)
        if err:
            return err
        for field in ("eligible", "preferred", "is_active"):
            if field in request.data:
                setattr(mapping, field, bool(request.data[field]))
        if "notes" in request.data:
            mapping.notes = str(request.data["notes"])
        mapping.save()
        if not mapping.is_active:
            # Organizer removal: clear the main shelter only when
            # this shelter is the organizer-set main shelter.
            _clear_main_shelter_if(mapping.family, mapping.shelter)
        return Response(ShelterVolunteerSerializer(mapping).data)

    def delete(self, request, shelter_id, family_id):
        """Remove mapping (soft: row kept inactive with its notes).
        Clearing the main shelter happens only when this shelter is
        the organizer-set main shelter."""
        mapping, err = self._mapping(request, shelter_id, family_id)
        if err:
            return err
        mapping.is_active = False
        mapping.preferred = False
        mapping.save(update_fields=["is_active", "preferred", "updated_at"])
        _clear_main_shelter_if(mapping.family, mapping.shelter)
        return Response(status=204)


class ShelterJoinLeaveView(APIView):
    """Volunteer self-service: join/leave a shelter in my program.

    The main shelter for auto-scheduling is organizer-only: joining
    a shelter never sets it (not even the first shelter joined, and
    rejoining never brings back a main shelter that was cleared).
    Leaving clears it only when the shelter being left is the
    organizer-set main shelter; leaving any other shelter leaves
    the main shelter unchanged."""

    serializer_class = ShelterVolunteerSerializer
    permission_classes = [IsAuthenticated]
    action = None  # join | leave

    def post(self, request, shelter_id):
        shelter = shelter_or_404(request, shelter_id)
        family = get_user_family(request.user)
        if family is None:
            return Response({"detail": "Register your family first."},
                            status=400)
        if _family_in_program(family.id, shelter.program) is None:
            return Response(
                {"detail": "Join Annalakshmi first (signup link), then "
                           "pick shelters."}, status=403)
        if self.action == "join":
            existing = ShelterVolunteer.objects.filter(
                shelter=shelter, family=family).first()
            if existing is not None and existing.is_active:
                # Already joined: no-op, so an organizer-set main
                # shelter (preferred mapping / source) is preserved.
                return Response(
                    ShelterVolunteerSerializer(existing).data, status=200)
            defaults = {"is_active": True,
                        # Never resurrect a stale preferred flag as
                        # the main shelter on a self-join/rejoin.
                        "preferred": False,
                        "source": ShelterVolunteer.Source.SELF,
                        "added_by": request.user}
            if existing is None:
                defaults["eligible"] = True
            # Reactivating keeps an organizer's eligible=False.
            mapping, created = ShelterVolunteer.objects.update_or_create(
                shelter=shelter, family=family, defaults=defaults)
            if existing is not None:
                # A main shelter left over from before this family
                # left/was removed must not come back on rejoin.
                _clear_main_shelter_if(family, shelter)
                mapping.family.refresh_from_db()
            return Response(ShelterVolunteerSerializer(mapping).data,
                            status=201 if created else 200)
        from apps.shifts.services import main_shelter_for_family

        main_before = main_shelter_for_family(shelter.program, family)
        leaving_main = main_before is not None and main_before.id == shelter.id
        mapping = ShelterVolunteer.objects.filter(
            shelter=shelter, family=family).first()
        if mapping is not None and (mapping.is_active or mapping.preferred):
            mapping.is_active = False
            mapping.preferred = False
            mapping.save(update_fields=["is_active", "preferred", "updated_at"])
        if leaving_main:
            _clear_main_shelter_if(family, shelter)
        family.refresh_from_db()
        main_after = main_shelter_for_family(shelter.program, family)
        detail = (
            "Left this shelter. Automatic Sunday offers stop until an "
            "organizer sets another main shelter. You can rejoin any time."
            if leaving_main else
            "Left this shelter. You can rejoin any time.")
        return Response({
            "detail": detail,
            "shelter_id": str(shelter.id),
            "main_shelter_cleared": leaving_main,
            "main_shelter_id": (str(main_after.id) if main_after else None),
            "main_shelter_name": main_after.name if main_after else None,
        })


class ShelterMenusView(APIView):
    """GET shelter menu selection (program members); POST add item
    from the global library (coordinator of this shelter/supervisor)."""

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.shifts.serializers import ShelterMenuSelectionSerializer

        return ShelterMenuSelectionSerializer

    def get(self, request, shelter_id):
        from apps.shifts.serializers import ShelterMenuSelectionSerializer

        shelter = shelter_or_404(request, shelter_id)
        qs = shelter.menu_selections.select_related("menu_item")
        if request.query_params.get("active", "true") != "false":
            qs = qs.filter(is_active=True)
        return Response(ShelterMenuSelectionSerializer(qs, many=True).data)

    def post(self, request, shelter_id):
        from apps.shifts.models import MenuItem, ShelterMenuSelection
        from apps.shifts.serializers import ShelterMenuSelectionSerializer

        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return err
        item = get_object_or_404(MenuItem, pk=request.data.get("menu_item_id")
                                 or request.data.get("menu_item"))
        selection, created = ShelterMenuSelection.objects.update_or_create(
            shelter=shelter, menu_item=item,
            defaults={"is_active": True, "added_by": request.user,
                      "serves_override": request.data.get("serves_override"),
                      "sort_order": int(request.data.get("sort_order") or 0),
                      "notes": request.data.get("notes", "")})
        return Response(ShelterMenuSelectionSerializer(selection).data,
                        status=201 if created else 200)


class ShelterMenuDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.shifts.serializers import ShelterMenuSelectionSerializer

        return ShelterMenuSelectionSerializer

    def _selection(self, request, shelter_id, selection_id):
        from apps.shifts.models import ShelterMenuSelection

        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return None, err
        return get_object_or_404(ShelterMenuSelection, pk=selection_id,
                                 shelter=shelter), None

    def patch(self, request, shelter_id, selection_id):
        from apps.shifts.serializers import ShelterMenuSelectionSerializer

        selection, err = self._selection(request, shelter_id, selection_id)
        if err:
            return err
        for field in ("serves_override", "sort_order", "notes"):
            if field in request.data:
                setattr(selection, field, request.data[field])
        if "is_active" in request.data:
            selection.is_active = bool(request.data["is_active"])
        selection.save()
        return Response(ShelterMenuSelectionSerializer(selection).data)

    def delete(self, request, shelter_id, selection_id):
        selection, err = self._selection(request, shelter_id, selection_id)
        if err:
            return err
        selection.is_active = False
        selection.save(update_fields=["is_active", "updated_at"])
        return Response(status=204)


class ShelterCoordinatorsView(APIView):
    """GET/POST shelters/{id}/coordinators/ — multiple coordinators per
    shelter; a coordinator may coordinate several shelters and need not
    be a volunteer anywhere. List: coordinator of this shelter,
    supervisor, or admin. Add (by phone; creates the login user if
    needed, never a family/volunteer profile): supervisor/admin only.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from .serializers import CoordinatorAssignmentSerializer

        return CoordinatorAssignmentSerializer

    def get(self, request, shelter_id):
        from .serializers import CoordinatorAssignmentSerializer

        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return err
        qs = shelter.coordinator_assignments.select_related("user", "shelter")
        if request.query_params.get("active", "true") != "false":
            qs = qs.filter(is_active=True)
        return Response(CoordinatorAssignmentSerializer(qs, many=True).data)

    def post(self, request, shelter_id):
        from apps.accounts.models import User
        from apps.core.utils import normalize_phone

        from .models import CoordinatorAssignment
        from .serializers import CoordinatorAssignmentSerializer

        shelter = shelter_or_404(request, shelter_id)
        if not can_manage_program(request.user, shelter.program):
            return Response(
                {"detail": "Only an organizer with setup access can appoint "
                           "organizers for a shelter."},
                status=403)
        phone = normalize_phone(request.data.get("phone", ""))
        if len(phone) < 11:
            return Response({"detail": "A valid phone is required."}, status=400)
        user, _ = User.objects.get_or_create(
            phone=phone, defaults={"name": request.data.get("name", "")})
        assignment, created = CoordinatorAssignment.objects.update_or_create(
            user=user, shelter=shelter,
            defaults={"is_active": True,
                      "role": CoordinatorAssignment.Role.COORDINATOR})
        return Response(CoordinatorAssignmentSerializer(assignment).data,
                        status=201 if created else 200)


class ShelterCoordinatorDetailView(APIView):
    """DELETE shelters/{id}/coordinators/{user_id}/ — supervisor/admin
    removes (deactivates) one coordinator; others keep working."""

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from .serializers import CoordinatorAssignmentSerializer

        return CoordinatorAssignmentSerializer

    def delete(self, request, shelter_id, user_id):
        from .models import CoordinatorAssignment

        shelter = shelter_or_404(request, shelter_id)
        if not can_manage_program(request.user, shelter.program):
            return Response(
                {"detail": "Only an organizer with setup access can remove "
                           "organizers for a shelter."},
                status=403)
        assignment = get_object_or_404(
            CoordinatorAssignment, shelter=shelter, user_id=user_id)
        program = shelter.program
        from apps.programs.models import ProgramSupervisor
        # Any Remove takes away ALL organizer access in this
        # program. Guard the last setup-access organizer.
        supervisor = ProgramSupervisor.objects.filter(
            program=program, user_id=user_id, is_active=True).first()
        if supervisor is not None and program.supervisors.filter(
                is_active=True).count() <= 1:
            return Response(
                {"detail": "This is the program's last organizer with "
                           "setup access. Appoint another one first."},
                status=409)
        CoordinatorAssignment.objects.filter(
            user_id=user_id, shelter__program=program,
            is_active=True).update(is_active=False)
        if supervisor is not None:
            supervisor.is_active = False
            supervisor.save(update_fields=["is_active", "updated_at"])
        return Response(status=204)


class MyShelterMappingsView(APIView):
    """GET me/shelter-mappings/?program=<slug> — the caller's family
    shelter join/mapping state across every program the family has
    actively joined. One row per mapping (left shelters included with
    joined/is_active false, so clients can render join/leave state
    against the shelter list). Supervisor/coordinator-only users with
    no family get an empty list, not an error."""

    serializer_class = MyShelterMappingSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response([])
        qs = ShelterVolunteer.objects.filter(
            family=family,
            shelter__program__memberships__family=family,
            shelter__program__memberships__status=(
                ProgramMembership.Status.ACTIVE),
        ).select_related("shelter", "shelter__program", "family",
                         "family__preferred_shelter").distinct()
        program_slug = request.query_params.get("program")
        if program_slug:
            qs = qs.filter(shelter__program__slug=program_slug)
        qs = qs.order_by("shelter__program__name", "shelter__name")
        rows = list(qs)
        from django.db.models import Count, Q

        counts = {row["id"]: row["n"] for row in Shelter.objects.filter(
            id__in=[r.shelter_id for r in rows]).annotate(n=Count(
                "volunteer_mappings",
                filter=Q(volunteer_mappings__is_active=True,
                         volunteer_mappings__eligible=True))).values("id", "n")}
        return Response(MyShelterMappingSerializer(
            rows, many=True,
            context={"request": request, "volunteer_counts": counts}).data)
