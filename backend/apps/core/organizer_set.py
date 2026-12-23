"""Set the organizer list to exactly five people (Kamal, Dec 22 2026).

Organizers are Preeti ji, Meenakshi ji, Hemant ji, Amit ji and Kamal.
Only they see the organizer view when they sign in from their numbers;
everyone else is volunteer only. Supervisor/coordinator grants for
everyone else are deactivated (rows kept for audit); volunteer
families and memberships are untouched. No messages are sent.

Matching is by first name among users who currently hold a
supervisor or coordinator grant, so no phone numbers live in code.
The run aborts without changes unless each of the five matches
exactly one such user.
"""
import re

from django.contrib.auth import get_user_model
from django.db import transaction

ORGANIZER_FIRST_NAMES = ("preeti", "meenakshi", "hemant", "amit", "kamal")
AUDIT_MARKER = "organizer_set"
SET_VERSION = "organizers-2026-12-22-v1"


def _first_name(name):
    tokens = re.findall(r"[a-z]+", (name or "").lower().lstrip("~"))
    return tokens[0] if tokens else ""


def _counts():
    from apps.families.models import Family
    from apps.programs.models import ProgramMembership, ProgramSupervisor
    from apps.shelters.models import CoordinatorAssignment

    supervisors = ProgramSupervisor.objects.filter(is_active=True)
    coordinators = CoordinatorAssignment.objects.filter(is_active=True)
    return {
        "active_supervisors": supervisors.values("user").distinct().count(),
        "active_coordinator_users": coordinators.values("user")
        .distinct().count(),
        "active_coordinator_grants": coordinators.count(),
        "active_families": Family.objects.filter(is_active=True).count(),
        "active_memberships": ProgramMembership.objects.filter(
            status=ProgramMembership.Status.ACTIVE).count(),
    }


def match_organizers():
    """Return {first_name: user}; raise ValueError unless 1:1."""
    from apps.programs.models import ProgramSupervisor
    from apps.shelters.models import CoordinatorAssignment

    user_ids = set(ProgramSupervisor.objects.filter(is_active=True)
                   .values_list("user_id", flat=True))
    user_ids |= set(CoordinatorAssignment.objects.filter(is_active=True)
                    .values_list("user_id", flat=True))
    User = get_user_model()
    holders = User.objects.filter(id__in=user_ids)
    matched = {}
    for first in ORGANIZER_FIRST_NAMES:
        hits = [u for u in holders if _first_name(u.name) == first]
        if len(hits) != 1:
            raise ValueError(
                f"organizer match for {first!r}: {len(hits)} users, "
                "expected exactly 1; aborting without changes")
        matched[first] = hits[0]
    return matched


def set_organizers(dry_run=True):
    from apps.programs.models import (
        ChannelConfigAuditLog,
        ProgramSupervisor,
        get_default_program,
    )
    from apps.shelters.models import CoordinatorAssignment, Shelter

    matched = match_organizers()
    keep_ids = {u.id for u in matched.values()}
    program = get_default_program()
    shelters = list(Shelter.objects.filter(is_active=True, program=program))
    report = {
        "set_version": SET_VERSION,
        "mode": "dry-run" if dry_run else "run",
        "matched_names": [matched[f].name for f in ORGANIZER_FIRST_NAMES],
        "before": _counts(),
    }
    if dry_run:
        report["would_deactivate_supervisors"] = (
            ProgramSupervisor.objects.filter(is_active=True)
            .exclude(user_id__in=keep_ids).count())
        report["would_deactivate_coordinator_grants"] = (
            CoordinatorAssignment.objects.filter(is_active=True)
            .exclude(user_id__in=keep_ids).count())
        return report
    with transaction.atomic():
        deactivated_supervisors = (
            ProgramSupervisor.objects.filter(is_active=True)
            .exclude(user_id__in=keep_ids).update(is_active=False))
        deactivated_coordinators = (
            CoordinatorAssignment.objects.filter(is_active=True)
            .exclude(user_id__in=keep_ids).update(is_active=False))
        for user in matched.values():
            ProgramSupervisor.objects.update_or_create(
                program=program, user=user, defaults={"is_active": True})
            for shelter in shelters:
                CoordinatorAssignment.objects.update_or_create(
                    user=user, shelter=shelter,
                    defaults={"is_active": True})
        # Staff/superuser also sees the organizer view; only the five
        # may keep it (in practice only Kamal holds it).
        User = get_user_model()
        demoted_staff = (User.objects.filter(is_staff=True)
                         .exclude(id__in=keep_ids)
                         .update(is_staff=False, is_superuser=False))
        report["deactivated_supervisors"] = deactivated_supervisors
        report["deactivated_coordinator_grants"] = deactivated_coordinators
        report["demoted_staff"] = demoted_staff
        report["after"] = _counts()
        ChannelConfigAuditLog.objects.create(
            program=program, changed_fields=[{AUDIT_MARKER: report}])
    return report


def last_organizer_report():
    from apps.programs.models import ChannelConfigAuditLog

    for log in ChannelConfigAuditLog.objects.order_by("-created_at")[:50]:
        fields = log.changed_fields
        if isinstance(fields, list) and fields and isinstance(fields[0], dict):
            report = fields[0].get(AUDIT_MARKER)
            if report and report.get("set_version") == SET_VERSION:
                return report
    return None
