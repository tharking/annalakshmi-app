"""Shared permission helpers.

Coordinator = staff/superuser OR an active CoordinatorAssignment OR
a Program Supervisor (for their program; without a shelter argument,
any supervision counts).
Privacy rule of thumb: a volunteer only ever sees their own family's
private fields; coordinators see what they need to run a shift.
"""
from rest_framework.permissions import BasePermission


def is_coordinator(user, shelter=None, program=None):
    if not user or not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    from apps.programs.permissions import is_program_supervisor
    from apps.shelters.models import CoordinatorAssignment

    if shelter is not None:
        program = program or shelter.program
    if program is not None:
        if is_program_supervisor(user, program):
            return True
    elif is_program_supervisor(user):
        return True
    qs = CoordinatorAssignment.objects.filter(user=user, is_active=True)
    if shelter is not None:
        qs = qs.filter(shelter=shelter)
    elif program is not None:
        qs = qs.filter(shelter__program=program)
    return qs.exists()


def get_user_family(user):
    """The family this login belongs to (via member link or creator), or None."""
    if not user or not user.is_authenticated:
        return None
    from apps.families.models import Family

    member = getattr(user, "family_member", None)
    if member is not None:
        return member.family
    return Family.objects.filter(created_by=user).first()


class IsCoordinatorOrAdmin(BasePermission):
    message = "Coordinator or admin access required."

    def has_permission(self, request, view):
        return is_coordinator(request.user)
