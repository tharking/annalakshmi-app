"""Program scoping helpers.

Access model:
- Global admin (staff/superuser): all programs.
- Program Supervisor: their program(s), full management.
- Shelter coordinator: the program(s) of their shelter(s).
- Volunteer family: programs they joined (ProgramMembership).
- A signed-in user with no program ties yet (new signup, legacy data)
  is scoped to the default Sewa Annalakshmi program only, which keeps
  single-program behavior unchanged and never leaks other programs.
"""
from apps.core.permissions import get_user_family


def is_global_admin(user):
    return bool(user and user.is_authenticated
                and (user.is_staff or user.is_superuser))


def is_program_supervisor(user, program=None):
    if not user or not user.is_authenticated:
        return False
    if is_global_admin(user):
        return True
    from .models import ProgramSupervisor

    qs = ProgramSupervisor.objects.filter(user=user, is_active=True)
    if program is not None:
        qs = qs.filter(program=program)
    return qs.exists()


def supervised_program_ids(user):
    from .models import ProgramSupervisor

    if not user or not user.is_authenticated:
        return set()
    return set(ProgramSupervisor.objects.filter(user=user, is_active=True)
               .values_list("program_id", flat=True))


def coordinator_program_ids(user):
    from apps.shelters.models import CoordinatorAssignment

    if not user or not user.is_authenticated:
        return set()
    return set(CoordinatorAssignment.objects.filter(user=user, is_active=True)
               .values_list("shelter__program_id", flat=True))


def member_program_ids(user):
    from .models import ProgramMembership

    family = get_user_family(user)
    if family is None:
        return set()
    return set(ProgramMembership.objects.filter(
        family=family, status=ProgramMembership.Status.ACTIVE)
        .values_list("program_id", flat=True))


def user_program_ids(user):
    """Programs this user may see. None means all (global admin)."""
    if is_global_admin(user):
        return None
    if not user or not user.is_authenticated:
        from .models import get_default_program

        return {get_default_program().id}
    ids = (supervised_program_ids(user) | coordinator_program_ids(user)
           | member_program_ids(user))
    if not ids:
        from .models import get_default_program

        ids = {get_default_program().id}
    return ids


def can_access_program(user, program):
    if program is None:
        return False
    ids = user_program_ids(user)
    return ids is None or program.id in ids


def can_manage_program(user, program):
    """Supervisor of this program, or global admin."""
    return is_global_admin(user) or is_program_supervisor(user, program)


def can_coordinate_program(user, program):
    """Supervisor, coordinator of a shelter in it, or global admin."""
    if can_manage_program(user, program):
        return True
    return program is not None and program.id in coordinator_program_ids(user)


def scope_to_user_programs(qs, user, program_field="program_id"):
    ids = user_program_ids(user)
    if ids is None:
        return qs
    return qs.filter(**{f"{program_field}__in": ids})


def coordinator_shelter_ids(user, program=None):
    """Shelter ids this user coordinates (optionally within one program)."""
    from apps.shelters.models import CoordinatorAssignment

    if not user or not user.is_authenticated:
        return []
    qs = CoordinatorAssignment.objects.filter(user=user, is_active=True)
    if program is not None:
        qs = qs.filter(shelter__program=program)
    return [str(pk) for pk in qs.values_list("shelter_id", flat=True)]


def roles_for_program(user, program):
    """All roles a user holds in one program (program-first model).

    The same person may be supervisor in program A, coordinator of one
    shelter in program B, and a plain volunteer in program C; each
    program resolves independently. ``roles`` lists every role held
    (a supervisor who also coordinates a shelter and whose family is a
    member gets all three), highest first. Global admin is reported
    as ``admin`` plus any concrete roles they also hold.
    """
    result = {"roles": [], "coordinator_shelter_ids": [],
              "is_supervisor": False, "is_coordinator": False,
              "is_volunteer": False, "is_admin": is_global_admin(user)}
    if program is None or not user or not user.is_authenticated:
        return result
    shelter_ids = coordinator_shelter_ids(user, program)
    result["coordinator_shelter_ids"] = shelter_ids
    # Concrete supervision only; global admin is reported separately
    # (is_program_supervisor() returns True for admins by design).
    result["is_supervisor"] = program.id in supervised_program_ids(user)
    result["is_coordinator"] = bool(shelter_ids)
    result["is_volunteer"] = program.id in member_program_ids(user)
    roles = []
    if result["is_admin"]:
        roles.append("admin")
    if result["is_supervisor"]:
        roles.append("supervisor")
    if result["is_coordinator"]:
        roles.append("coordinator")
    if result["is_volunteer"]:
        roles.append("volunteer")
    result["roles"] = roles
    return result


def primary_role(user, program):
    """Highest role in a program, or None (legacy ``my_role`` value)."""
    roles = roles_for_program(user, program)["roles"]
    return roles[0] if roles else None


def user_program_roles(user):
    """[{program_id, program_slug, roles, coordinator_shelter_ids, ...}]
    for every program the user can access. Drives program-first UI:
    pick a program, then capabilities follow the roles in it."""
    from .models import Program

    ids = user_program_ids(user)
    qs = Program.objects.filter(is_active=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    out = []
    for program in qs:
        entry = {"program_id": str(program.id), "program_slug": program.slug,
                 "program_name": program.name}
        entry.update(roles_for_program(user, program))
        out.append(entry)
    return out


def is_shelter_coordinator(user, shelter):
    """Coordinator of this specific shelter (not supervisor/admin)."""
    if shelter is None or not user or not user.is_authenticated:
        return False
    return str(shelter.id) in coordinator_shelter_ids(user, shelter.program)


def can_coordinate_shelter(user, shelter):
    """May run this shelter's shifts/menus/posts: its coordinator, the
    program supervisor, or global admin. A coordinator of a different
    shelter (even in the same program) may not."""
    if shelter is None:
        return False
    return (is_global_admin(user)
            or is_program_supervisor(user, shelter.program)
            or is_shelter_coordinator(user, shelter))
