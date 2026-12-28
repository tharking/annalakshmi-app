"""Organizer access + blocked numbers.

One source of truth each:
- Organizers are the active ProgramSupervisor rows (plus their
  coordinator grants). The settings page lists their numbers;
  adding/removing a number there is the ONLY in-app way to change
  organizer access.
- Blocked numbers live on Program.blocked_phone_numbers.

Blocking is family-wide in effect: if any number in a family is
blocked, that family cannot sign up to host/join/deliver or be
auto-scheduled, so signing in from another family number is not a
bypass. Sign-in, profile, and history are never blocked.
"""
from django.contrib.auth import get_user_model
from django.db import transaction

from apps.core.utils import normalize_phone

from .models import ProgramAccessAuditLog, ProgramSupervisor

BLOCKED_DETAIL = (
    "This number is blocked from signups, so it cannot host, join, "
    "or deliver. Please contact an organizer.")
BLOCKED_CODE = "number_blocked"


class BlockedNumberError(ValueError):
    code = BLOCKED_CODE


def blocked_numbers(program):
    return [normalize_phone(n) for n in (program.blocked_phone_numbers or [])
            if normalize_phone(n)]


def is_phone_blocked(program, phone):
    normalized = normalize_phone(phone)
    return bool(normalized) and normalized in blocked_numbers(program)


def family_blocked(program, family):
    if family is None:
        return False
    blocked = set(blocked_numbers(program))
    if not blocked:
        return False
    phones = {normalize_phone(p) for p in
              family.members.exclude(phone="").values_list("phone", flat=True)}
    return bool(phones & blocked)


def user_blocked(program, user, family=None):
    if user is not None and is_phone_blocked(program, getattr(user, "phone", "")):
        return True
    return family_blocked(program, family)


def ensure_family_not_blocked(program, family):
    if family_blocked(program, family):
        raise BlockedNumberError(BLOCKED_DETAIL)


def organizer_rows(program):
    rows = (ProgramSupervisor.objects.filter(program=program, is_active=True)
            .select_related("user").order_by("user__name", "user__phone"))
    seen, out = set(), []
    for row in rows:
        phone = normalize_phone(row.user.phone)
        if phone in seen:
            continue
        seen.add(phone)
        out.append({"phone": phone, "name": row.user.name or "",
                    "user_id": str(row.user_id)})
    return out


def _audit(program, actor, action, phone):
    ProgramAccessAuditLog.objects.create(
        program=program, actor=actor, action=action, phone=phone)


def add_organizer(program, actor, phone, name=""):
    """Grant organizer access to a number. Returns (row, created)."""
    from apps.families.models import FamilyMember
    from apps.shelters.models import CoordinatorAssignment, Shelter

    phone = normalize_phone(phone)
    if not phone or len(phone) < 8:
        raise ValueError("Enter a valid mobile number.")
    if is_phone_blocked(program, phone):
        raise ValueError(
            "That number is on the blocked list. Unblock it first, "
            "then add it as an organizer.")
    User = get_user_model()
    with transaction.atomic():
        user = User.objects.filter(phone=phone).first()
        if user is None:
            user = User.objects.create(phone=phone, name=(name or "").strip())
        elif name and not user.name:
            user.name = name.strip()
            user.save(update_fields=["name"])
        _row, created = ProgramSupervisor.objects.update_or_create(
            program=program, user=user,
            defaults={"is_active": True, "added_by": actor})
        for shelter in Shelter.objects.filter(program=program, is_active=True):
            CoordinatorAssignment.objects.update_or_create(
                user=user, shelter=shelter, defaults={"is_active": True})
        member = FamilyMember.objects.filter(phone=phone).first()
        if member is not None and member.user_id is None:
            member.user = user
            member.save(update_fields=["user", "updated_at"])
        if created:
            _audit(program, actor,
                   ProgramAccessAuditLog.Action.ORGANIZER_ADDED, phone)
    return {"phone": phone, "name": user.name or "",
            "user_id": str(user.id)}, created


def remove_organizer(program, actor, phone):
    from apps.shelters.models import CoordinatorAssignment

    phone = normalize_phone(phone)
    if actor is not None and normalize_phone(actor.phone) == phone:
        raise ValueError(
            "You cannot remove your own organizer access. "
            "Ask another organizer.")
    User = get_user_model()
    user = User.objects.filter(phone=phone).first()
    active = ProgramSupervisor.objects.filter(program=program, is_active=True)
    if user is None or not active.filter(user=user).exists():
        return False
    if active.values("user").distinct().count() <= 1:
        raise ValueError(
            "This is the last organizer, so their access cannot be removed.")
    with transaction.atomic():
        active.filter(user=user).update(is_active=False)
        CoordinatorAssignment.objects.filter(
            user=user, is_active=True,
            shelter__program=program).update(is_active=False)
        _audit(program, actor,
               ProgramAccessAuditLog.Action.ORGANIZER_REMOVED, phone)
    return True


def block_number(program, actor, phone):
    phone = normalize_phone(phone)
    if not phone or len(phone) < 8:
        raise ValueError("Enter a valid mobile number.")
    if actor is not None and normalize_phone(actor.phone) == phone:
        raise ValueError("You cannot block your own number.")
    if phone in {row["phone"] for row in organizer_rows(program)}:
        raise ValueError(
            "That number has organizer access. Remove organizer "
            "access first, then block it.")
    current = blocked_numbers(program)
    if phone in current:
        return False
    with transaction.atomic():
        program.blocked_phone_numbers = sorted([*current, phone])
        program.save(update_fields=["blocked_phone_numbers", "updated_at"])
        _audit(program, actor,
               ProgramAccessAuditLog.Action.NUMBER_BLOCKED, phone)
    return True


def unblock_number(program, actor, phone):
    phone = normalize_phone(phone)
    current = blocked_numbers(program)
    if phone not in current:
        return False
    with transaction.atomic():
        program.blocked_phone_numbers = [n for n in current if n != phone]
        program.save(update_fields=["blocked_phone_numbers", "updated_at"])
        _audit(program, actor,
               ProgramAccessAuditLog.Action.NUMBER_UNBLOCKED, phone)
    return True


def beta_numbers(program):
    return [normalize_phone(n) for n in
            (program.beta_allowlist_phone_numbers or [])
            if normalize_phone(n)]


def beta_add(program, actor, phone):
    phone = normalize_phone(phone)
    if not phone or len(phone) < 8:
        raise ValueError("Enter a valid mobile number.")
    if is_phone_blocked(program, phone):
        raise ValueError(
            "That number is on the blocked list. Unblock it first, "
            "then add it to the beta list.")
    current = beta_numbers(program)
    if phone in current:
        return False
    with transaction.atomic():
        program.beta_allowlist_phone_numbers = sorted([*current, phone])
        program.save(update_fields=[
            "beta_allowlist_phone_numbers", "updated_at"])
        _audit(program, actor,
               ProgramAccessAuditLog.Action.BETA_ADDED, phone)
    return True


def beta_remove(program, actor, phone):
    phone = normalize_phone(phone)
    current = beta_numbers(program)
    if phone not in current:
        return False
    with transaction.atomic():
        program.beta_allowlist_phone_numbers = [
            n for n in current if n != phone]
        program.save(update_fields=[
            "beta_allowlist_phone_numbers", "updated_at"])
        _audit(program, actor,
               ProgramAccessAuditLog.Action.BETA_REMOVED, phone)
    return True


def access_settings_payload(program, actor=None):
    organizers = organizer_rows(program)
    for row in organizers:
        row["is_self"] = bool(
            actor is not None
            and normalize_phone(actor.phone) == row["phone"])
    return {
        "requires_organizer_invite": bool(
            program.requires_organizer_invite),
        "organizers": organizers,
        "blocked_numbers": [{"phone": n} for n in blocked_numbers(program)],
        "beta_numbers": [{"phone": n} for n in beta_numbers(program)],
        "audit": [{
            "action": log.action, "phone": log.phone,
            "actor_name": log.actor.name if log.actor else "",
            "created_at": log.created_at.isoformat(),
        } for log in program.access_audit.select_related("actor")[:20]],
    }
