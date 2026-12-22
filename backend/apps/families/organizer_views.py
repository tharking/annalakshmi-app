"""Organizer family cleanup (O11c): merge + orphan cleanup.

Program-supervisor (setup access) only, program-scoped: both
families must be active members of THIS program, so a supervisor of
one program can never merge/delete another program's families.
Global admin passes via can_manage_program. The staff-only admin/
endpoints (merge-duplicates / cleanup-orphan-families commands) stay
as the platform-operator path; these are the in-app organizer path
with preview counts and an explicit confirm.
"""
from django.conf import settings
from django.db.models import Exists, OuterRef
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.programs.models import ProgramMembership
from apps.programs.views import _program_or_404

from .merge import merge_families
from .models import Family, FamilyMember
from .serializers import FamilySerializer


def _truthy(value):
    return value is True or str(value or "").strip().lower() in (
        "true", "1", "yes")


def _program_family(program, family_id):
    if not family_id:
        return None
    return Family.objects.filter(
        pk=family_id, is_active=True,
        program_memberships__program=program,
        program_memberships__status=ProgramMembership.Status.ACTIVE,
    ).distinct().first()


def _family_counts(family):
    return {
        "family_id": str(family.id), "family_name": family.name,
        "members": family.members.count(),
        "service_records": family.service_records.count(),
        "shift_offers": family.shift_offers.count(),
        "has_phone": family.members.exclude(phone="").exists(),
        "has_login": family.members.filter(user__isnull=False).exists(),
    }


class FamilyMergeView(APIView):
    """POST programs/{slug}/families/merge/
    {surviving_family_id, absorbed_family_id, confirm?}

    Without confirm: preview counts only, nothing written. With
    confirm=true: merge_families (history/memberships/offers move to
    the surviving family, absorbed deleted, note recorded).
    """

    serializer_class = FamilySerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        surviving = _program_family(
            program, request.data.get("surviving_family_id"))
        absorbed = _program_family(
            program, request.data.get("absorbed_family_id"))
        if surviving is None or absorbed is None:
            return Response(
                {"detail": "Pick two active volunteer families in "
                           "this program to merge."}, status=400)
        if surviving.pk == absorbed.pk:
            return Response(
                {"detail": "Pick two different families."}, status=400)
        preview = {"surviving": _family_counts(surviving),
                   "absorbed": _family_counts(absorbed)}
        if not _truthy(request.data.get("confirm")):
            return Response({"mode": "preview", **preview,
                             "detail": "Preview only; nothing merged. "
                                       "Confirm to merge."})
        counts = merge_families(surviving, absorbed, actor=request.user)
        surviving.refresh_from_db()
        return Response({"mode": "merged", **preview, "result": counts,
                         "surviving_after": _family_counts(surviving)})


def _orphan_families(program):
    """Name-only families in this program: no member phone at all.

    Scoped to active memberships of this program AND no active
    membership anywhere else, so cleanup here can never delete a
    family another program still uses. Families with a login are
    never orphans (their member carries the login phone; the check
    is belt-and-braces)."""
    has_phone = FamilyMember.objects.filter(
        family=OuterRef("pk")).exclude(phone="")
    has_login = FamilyMember.objects.filter(
        family=OuterRef("pk"), user__isnull=False)
    other_program = ProgramMembership.objects.filter(
        family=OuterRef("pk"),
        status=ProgramMembership.Status.ACTIVE).exclude(program=program)
    return Family.objects.filter(
        program_memberships__program=program,
        program_memberships__status=ProgramMembership.Status.ACTIVE,
    ).annotate(_has_phone=Exists(has_phone),
               _has_login=Exists(has_login),
               _other_program=Exists(other_program)).filter(
        _has_phone=False, _has_login=False,
        _other_program=False).distinct()


class OrphanCleanupView(APIView):
    """POST programs/{slug}/families/orphan-cleanup/ {mode}

    mode=dry-run (default): counts + names, nothing deleted.
    mode=run: delete those name-only families (service records
    cascade, counted first). Production run needs
    confirm_production=true, mirroring the staff command.
    """

    serializer_class = FamilySerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response(
                {"detail": "mode must be 'dry-run' or 'run'."},
                status=400)
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if mode == "run" and environment == "production" and not _truthy(
                request.data.get("confirm_production")):
            return Response(
                {"detail": "Refusing cleanup in production without "
                           "confirm_production=true. Dry-run first."},
                status=403)
        orphans = list(_orphan_families(program))
        counts = {
            "orphan_families": len(orphans),
            "members_removed": sum(f.members.count() for f in orphans),
            "service_records_removed": sum(
                f.service_records.count() for f in orphans),
            "families_removed": 0,
        }
        names = [f.name for f in orphans[:50]]
        if mode == "run":
            for family in orphans:
                family.delete()
                counts["families_removed"] += 1
        return Response({"mode": mode, "environment": environment,
                         "counts": counts, "family_names": names})
