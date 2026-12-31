"""Onboarding join-family service (Kamal, Dec 27 2026).

New-user flows, all after mobile + WhatsApp OTP:
  download-app join, organizer WhatsApp/link invite, family member
  adding a number, Signup host invite, FB/IG/WhatsApp signup link.

Order: OTP -> first/last name -> post-auth confirmation of the link
context (program / family / Signup) -> program pick (auto when a
single program and no context) -> family setup (same-last-name
suggestions, search, create a family group, or skip to a default
one-member family). A number already in a family record signs
straight into that family (accounts claim) and only confirms.

State persists server-side (OnboardingState): incomplete onboarding
reprompts on every launch; skipped steps stay resumable from the
Home alert / Profile. Reuses FamilyJoinRequest (approval + WhatsApp
family_join_request template + merge), SignupInviteLink redemption,
and program membership; the only new token is FamilyInvite
(1-year, single-use, hashed).

Invite phase 1 (Kamal, Dec 27 2026): no paste-a-link step. An
invite created for a number stores only that number's hash; after
OTP sign-in the server matches live invites by hash and presents
the same context confirmation, even when the person downloaded
the app separately and no token ever reached the device. Nothing
joins until they confirm; a forwarded invite (different number)
never matches.
"""
import hashlib
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.core.permissions import get_user_family
from apps.core.utils import (
    display_name,
    is_placeholder_family_name,
    is_placeholder_person_name,
    normalize_phone,
    phone_hash,
)

from .join_requests import (
    _searchable_families,
    adult_bubbles,
    ensure_member_connected,
    expire_stale_join_requests,
    privacy_family_payload,
    requester_blocker,
    requester_payload,
)
from .models import (
    Family,
    FamilyInvite,
    FamilyJoinRequest,
    FamilyMember,
    OnboardingState,
)

_PHONE_LIKE = re.compile(r"^[+()\d\s.-]{7,}$")


class OnboardingError(Exception):
    def __init__(self, detail, code, status=400, extra=None):
        super().__init__(detail)
        self.detail, self.code, self.status = detail, code, status
        self.extra = extra or {}


def get_state(user):
    state, _ = OnboardingState.objects.get_or_create(user=user)
    return state


def _split_name(name):
    parts = str(name or "").strip().split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def _real_name(name):
    return bool(name) and not is_placeholder_person_name(name) \
        and not _PHONE_LIKE.match(str(name).strip())


def _fresh_family(user):
    """User's family, queried fresh: after a merge in the same
    request the cached member relation points at the deleted
    absorbed family."""
    member = FamilyMember.objects.filter(user=user).select_related(
        "family").first()
    if member is not None:
        return member.family
    return Family.objects.filter(created_by=user).first()


def _own_member(user, family):
    if family is None:
        return None
    member = getattr(user, "family_member", None)
    if member is not None and member.family_id == family.id:
        return member
    return family.members.filter(user=user).first()


def _organizer_only(user, family):
    if family is not None:
        return False
    from apps.programs.models import ProgramSupervisor
    from apps.shelters.models import CoordinatorAssignment

    return bool(user.is_staff or user.is_superuser
                or ProgramSupervisor.objects.filter(
                    user=user, is_active=True).exists()
                or CoordinatorAssignment.objects.filter(user=user).exists())


def _joined_programs(family):
    if family is None:
        return []
    from apps.programs.models import ProgramMembership

    return [m.program for m in family.program_memberships.filter(
        status=ProgramMembership.Status.ACTIVE).select_related(
        "program").order_by("created_at")]


def program_payload(program, joined=False):
    return {
        "id": str(program.id), "slug": program.slug,
        "name": program.name, "brand_name": program.brand_name,
        "tagline": program.tagline, "logo_url": program.logo_url,
        "city": program.city, "region": program.region,
        "is_default": program.is_default, "joined": joined,
        "requires_organizer_invite": bool(
            getattr(program, "requires_organizer_invite", False)),
    }


def own_family_payload(user, family):
    """Own family bubbles for the confirmation card: every member's
    first name (+ adult avatar). This is the signed-in user's own
    family, already visible in full via families/me/."""
    if family is None:
        return None
    bubbles = []
    members = sorted(family.members.all(),
                     key=lambda m: (m.is_minor, not m.is_primary,
                                    m.name.lower()))
    for member in members:
        if is_placeholder_person_name(member.name):
            continue
        first = display_name(member.name, fallback="").split()
        if not first:
            continue
        avatar_url = None
        linked = getattr(member, "user", None)
        if not member.is_minor and linked is not None \
                and getattr(linked, "profile_picture", None):
            from apps.core.utils import public_media_url

            avatar_url = public_media_url(linked.profile_picture.url)
        bubbles.append({
            "first_name": first[0], "avatar_url": avatar_url,
            "is_minor": member.is_minor,
            "is_you": member.user_id == user.id,
        })
    return {
        "id": str(family.id),
        "name": display_name(family.name, fallback=""),
        "members": bubbles,
        "adult_members": adult_bubbles(family),
    }


def _inferred_family_complete(user, family):
    """Pre-existing family: claimed record / added by someone else /
    already has other members. Never push these users into setup."""
    if family is None:
        return False
    if family.members.count() > 1:
        return True
    member = _own_member(user, family)
    if member is not None and member.profile_details_source in (
            "claim", "family", "supervisor_csv", "supervisor_create",
            "import"):
        return True
    return bool(family.created_by_id and family.created_by_id != user.id
                and not is_placeholder_family_name(family.name))


def _pending_join_request(user):
    expire_stale_join_requests(user=user)
    return FamilyJoinRequest.objects.filter(
        requester_user=user,
        status=FamilyJoinRequest.Status.PENDING).select_related(
        "target_family").first()


def _confirmation(state, user, family):
    """Post-auth confirmation card for stored link context, or None
    when there is nothing unconfirmed to confirm."""
    if state.context_confirmed_at or not state.context_set_at:
        return None
    program = state.context_program
    target_family = None
    signup = None
    expires_at = None
    if state.context_family_invite_id:
        invite = state.context_family_invite
        program = program or invite.program
        target_family = invite.family
        expires_at = invite.expires_at
    if state.context_signup_invite_id:
        from apps.shifts.invite_links import public_landing_payload
        from apps.shifts.services import primary_of

        link = state.context_signup_invite
        program = program or link.program
        landing = public_landing_payload(link)
        start_time = primary_of(link.shift).start_time
        signup = {
            "start_time": start_time.isoformat() if start_time else None,
            "shift_id": str(link.shift_id),
            "date": landing["date"],
            "shelters": landing["shelters"],
            "host_family_name": landing["host_family_name"],
            "role_intent": landing["role_intent"],
            "open_roles": landing["open_roles"],
            "status": landing["status"],
        }
        expires_at = link.expires_at
    if target_family is None:
        target_family = state.context_family
    if program is None and target_family is not None:
        joined = _joined_programs(target_family)
        program = joined[0] if joined else None
    joined_ids = {p.id for p in _joined_programs(family)}
    return {
        "required": True,
        "source": state.source,
        "matched_by": state.context_matched_by or "link",
        "program": (program_payload(
            program, joined=program.id in joined_ids)
            if program is not None else None),
        "family": (privacy_family_payload(target_family)
                   if target_family is not None
                   and (family is None or target_family.id != family.id)
                   else own_family_payload(user, family)),
        "signup": signup,
        "role": state.context_role or None,
        "expires_at": expires_at.isoformat() if expires_at else None,
    }


def derive(user, state=None):
    state = state or get_state(user)
    family = _fresh_family(user)
    organizer_only = _organizer_only(user, family)
    first, last = state.first_name, state.last_name
    if not first and _real_name(user.name):
        first, last = _split_name(user.name)
    inferred = _inferred_family_complete(user, family)
    # An imported or prefilled surname is editable until the volunteer
    # confirms it. Preserve established families and completed setups.
    review_name = not (state.name_completed_at or inferred
                       or state.family_completed_at or state.family_skipped_at
                       or state.completed_at)
    needs_name = not organizer_only and (not _real_name(user.name) or review_name)
    joined = _joined_programs(family)
    needs_program = not organizer_only and not joined
    pending = None if organizer_only else _pending_join_request(user)
    family_done = bool(state.family_completed_at) or inferred
    needs_family = not organizer_only and not family_done
    confirmation = _confirmation(state, user, family)
    # A family-invite / existing-family confirmation settles the
    # family step; do not also demand family setup before it.
    family_skipped = bool(state.family_skipped_at) and needs_family
    # Phase 2: no program skip. Every user must belong to a
    # program before anything else; only family setup may skip.
    program_skipped = False
    is_complete = not (needs_name or needs_program or needs_family
                       or pending or confirmation)
    if needs_name:
        next_step = "name"
    elif confirmation:
        next_step = "confirm_context"
    elif pending:
        next_step = "family_join_pending"
    elif needs_program:
        next_step = "program"
    elif needs_family:
        next_step = "family"
    else:
        next_step = "done"
    resumable = []
    if family_skipped:
        resumable.append("family")
    if pending:
        resumable.append("family_join_pending")
    blocking = bool(needs_name or confirmation or needs_program
                    or (needs_family and not family_skipped and not pending))
    return {
        "state": state, "family": family, "first_name": first,
        "last_name": last, "needs_name": needs_name,
        "needs_program": needs_program, "needs_family_setup": needs_family,
        "family_inferred_complete": inferred,
        "family_skipped": family_skipped,
        "program_skipped": program_skipped,
        "pending_join_request": pending,
        "confirmation": confirmation, "joined_programs": joined,
        "is_complete": is_complete, "blocking": blocking,
        "next_step": next_step, "resumable_steps": resumable,
        "organizer_only": organizer_only,
    }


def match_number_invite(user, state=None):
    """Server-side invite matching after OTP (phase 1).

    Finds a live FamilyInvite bound to this login's number hash
    and stores it as the confirmation context -- the token never
    has to reach the device, so downloading the app separately,
    losing the link, or opening it on another phone all land on
    the same "Is this you?" confirmation. Family invites (more
    specific) win over organizer invites; oldest first; one at a
    time, the next surfaces after this one is confirmed.

    Skips invites that cannot apply: already in that family,
    established family that cannot merge by invite, or already
    joined that program. An unconfirmed link context already on
    the state wins and is never overwritten. Returns True when a
    context was set. Nothing joins here; confirm_context does.
    """
    state = state or get_state(user)
    if state.context_set_at and not state.context_confirmed_at:
        return False
    bound = phone_hash(user.phone or "")
    if not bound:
        return False
    from django.db.models import Case, IntegerField, Value, When

    candidates = (
        FamilyInvite.objects.select_related("family", "program")
        .filter(invited_phone_hash=bound, redeemed_at__isnull=True,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now())
        .annotate(_family_first=Case(
            When(family__isnull=False, then=Value(0)),
            default=Value(1), output_field=IntegerField()))
        .order_by("_family_first", "created_at"))
    family = _fresh_family(user)
    joined_ids = {p.id for p in _joined_programs(family)}
    for invite in candidates:
        if invite.family_id:
            if family is not None and family.id == invite.family_id:
                continue
            if family is not None and requester_blocker(user) is not None:
                continue
        elif invite.program_id and invite.program_id in joined_ids:
            continue
        state.context_family_invite = invite
        state.context_family = invite.family
        state.context_program = invite.program
        state.context_signup_invite = None
        state.context_role = ""
        state.context_matched_by = "number"
        state.context_set_at = timezone.now()
        state.context_confirmed_at = None
        state.source = (
            OnboardingState.Source.FAMILY_INVITE if invite.family_id
            else OnboardingState.Source.ORGANIZER_INVITE)
        fields = ["context_family_invite", "context_family",
                  "context_program", "context_signup_invite",
                  "context_role", "context_matched_by",
                  "context_set_at", "context_confirmed_at", "source"]
        # Prefill (never complete) the name step from the invite.
        if not state.first_name and _real_name(invite.invited_name):
            first, last = _split_name(invite.invited_name)
            state.first_name, state.last_name = first, last
            fields += ["first_name", "last_name"]
        state.save(update_fields=[*fields, "updated_at"])
        return True
    return False


def state_payload(user):
    # After OTP, a number-bound invite surfaces on its own: the
    # first state fetch (and every later one, e.g. an invite
    # created after signup) matches by hash before deriving.
    match_number_invite(user)
    d = derive(user)
    state, family = d["state"], d["family"]
    now = timezone.now()
    if d["is_complete"] and not state.completed_at:
        state.completed_at = now
        state.save(update_fields=["completed_at", "updated_at"])
    elif not d["is_complete"] and state.completed_at:
        state.completed_at = None
        state.save(update_fields=["completed_at", "updated_at"])
    from apps.programs.models import Program

    active = list(Program.objects.filter(is_active=True).order_by("name"))
    joined_ids = {p.id for p in d["joined_programs"]}
    auto_program = None
    if d["needs_program"]:
        if state.context_program_id and (
                state.context_family_invite_id
                or state.context_signup_invite_id
                or not state.context_program.requires_organizer_invite):
            auto_program = state.context_program
        elif len(active) == 1 and not active[0].requires_organizer_invite:
            auto_program = active[0]
    pending = d["pending_join_request"]
    return {
        "user": {
            "id": str(user.id), "name": user.name if _real_name(user.name) else "",
            "first_name": d["first_name"], "last_name": d["last_name"],
            "phone": user.phone,
        },
        "needs_name": d["needs_name"],
        "needs_program": d["needs_program"],
        "needs_family_setup": d["needs_family_setup"],
        "family_skipped": d["family_skipped"],
        "program_skipped": d["program_skipped"],
        "skipped_steps": [s for s in ("program", "family")
                          if d[f"{s}_skipped"]],
        "resumable_steps": d["resumable_steps"],
        "is_complete": d["is_complete"],
        "blocking": d["blocking"],
        "reprompt_on_launch": not d["is_complete"],
        "home_alert": bool(d["resumable_steps"] or pending),
        "next_step": d["next_step"],
        "source": state.source or OnboardingState.Source.APP,
        "family_mode": state.family_mode or (
            OnboardingState.FamilyMode.EXISTING_NUMBER
            if d["family_inferred_complete"] else ""),
        "family": own_family_payload(user, family),
        "programs_joined": [program_payload(p, joined=True)
                            for p in d["joined_programs"]],
        "available_programs": [
            program_payload(p, joined=p.id in joined_ids) for p in active]
        if d["needs_program"] else [],
        "program_auto_assign": {
            "available": auto_program is not None,
            "program": (program_payload(auto_program)
                        if auto_program is not None else None),
        },
        "confirmation": d["confirmation"],
        "pending_join_request": (
            requester_payload(pending) if pending else None),
        "same_last_name_suggestions": (
            same_last_name_suggestions(user, d["last_name"])
            if d["needs_family_setup"] and not d["needs_name"] and not pending else []),
    }


def submit_name(user, first_name, last_name):
    first = str(first_name or "").strip()[:80]
    last = str(last_name or "").strip()[:80]
    if not first or not last or not _real_name(f"{first} {last}"):
        raise OnboardingError(
            "Please enter your first and last name.",
            "name_required")
    state = get_state(user)
    previous_name = user.name
    user.name = f"{first} {last}"[:120]
    user.save(update_fields=["name", "updated_at"])
    family = get_user_family(user)
    member = _own_member(user, family)
    if member is not None and (is_placeholder_person_name(member.name)
                               or member.user_id == user.id):
        member.name = user.name
        member.save(update_fields=["name", "updated_at"])
    if (family and family.created_by_id == user.pk and not state.family_completed_at
            and not family.members.exclude(user=user).exists()
            and (is_placeholder_family_name(family.name) or family.name == previous_name)):
        family.name = f"{last} family"
        family.save(update_fields=["name", "updated_at"])
    state.first_name, state.last_name = first, last
    state.name_completed_at = timezone.now()
    state.save(update_fields=["first_name", "last_name",
                              "name_completed_at", "updated_at"])
    return state_payload(user)


def ensure_default_family(user):
    """The one-member family every number starts with (OTP signup
    normally created it; organizer-only/claim-conflict logins may
    not have one)."""
    family = _fresh_family(user)
    if family is not None:
        return family
    state = get_state(user)
    last = state.last_name or _split_name(user.name)[1]
    family = Family.objects.create(
        name=f"{last} family" if last else "My family",
        created_by=user)
    FamilyMember.objects.create(
        family=family, user=user,
        name=user.name if _real_name(user.name) else "Me",
        relationship=FamilyMember.Relationship.SELF,
        phone=user.phone, phone_verified=True, is_primary=True)
    return family


def _join_program(user, family, program, joined_via, via_invite=False):
    from apps.programs.access import user_blocked
    from apps.programs.models import ProgramMembership

    already = ProgramMembership.objects.filter(
        program=program, family=family,
        status=ProgramMembership.Status.ACTIVE).exists()
    if (program.requires_organizer_invite and not via_invite
            and not already):
        raise OnboardingError(
            "This program is invite-only. Ask an organizer to "
            "invite your number, then open that invite link.",
            "organizer_invite_required", status=403)
    if user_blocked(program, user, family):
        raise OnboardingError(
            "This number is blocked from signups in this program. "
            "Please contact an organizer.", "number_blocked", status=403)
    membership, created = ProgramMembership.objects.update_or_create(
        program=program, family=family,
        defaults={"status": ProgramMembership.Status.ACTIVE,
                  "joined_via": joined_via, "added_by": user})
    from apps.communications.models import WhatsAppOptIn
    from apps.communications.optin import ensure_opt_in

    ensure_opt_in(program, family, status=WhatsAppOptIn.Status.CONFIRMED,
                  basis="Joined during onboarding after WhatsApp OTP "
                        "verification",
                  source="signup", recorded_by=user)
    return membership, created


def pick_program(user, program_slug=None):
    """Pick a program, or auto-assign: link context wins, else the
    single active program. Multiple programs + no pick = 400 with
    the list, so the app can show the picker."""
    from apps.programs.models import Program

    state = get_state(user)
    family = ensure_default_family(user)
    auto_assigned = False
    program = None
    if program_slug:
        program = Program.objects.filter(
            slug=program_slug, is_active=True).first()
        if program is None:
            raise OnboardingError("Unknown program.", "unknown_program",
                                  status=404)
    elif state.context_program_id:
        program = state.context_program
        auto_assigned = True
    else:
        active = list(Program.objects.filter(is_active=True)[:2])
        if len(active) == 1:
            program = active[0]
            auto_assigned = True
        elif not active:
            raise OnboardingError(
                "No program is open for signup yet.", "no_programs",
                status=409)
        else:
            raise OnboardingError(
                "Pick your program to continue.", "program_required",
                extra={"available_programs": [
                    program_payload(p) for p in Program.objects.filter(
                        is_active=True).order_by("name")]})
    _join_program(user, family, program,
                  "onboarding_auto" if auto_assigned else "onboarding_pick")
    state.program_completed_at = timezone.now()
    state.program_skipped_at = None
    state.save(update_fields=["program_completed_at",
                              "program_skipped_at", "updated_at"])
    payload = state_payload(user)
    payload["joined_program"] = program_payload(program, joined=True)
    payload["auto_assigned"] = auto_assigned
    return payload


def skip_program(user):
    """No program skip (Kamal, Dec 27 2026): every user must
    belong to a program. Only family setup may be skipped."""
    raise OnboardingError(
        "Join a program to continue. Family setup can be "
        "skipped, joining a program cannot.",
        "program_required", status=409)


def same_last_name_suggestions(user, last_name=None):
    """Existing families sharing the user's last name (family name
    or an adult member's last name). Privacy payload only."""
    if last_name is None:
        d = derive(user)
        if d["needs_name"]:
            return []
        last_name = d["last_name"]
    last = str(last_name or "").strip()
    if len(last) < 2:
        return []
    adult_match = FamilyMember.objects.filter(
        family=OuterRef("pk"), name__iendswith=f" {last}").filter(
        Q(is_minor_override__isnull=True) | Q(is_minor_override=False))
    families = (_searchable_families(user)
                .annotate(_adult_match=Exists(adult_match))
                .filter(Q(name__icontains=last) | Q(_adult_match=True))
                .prefetch_related("members").order_by("name")[:20])
    results = []
    for family in families:
        if is_placeholder_family_name(family.name):
            continue
        payload = privacy_family_payload(family)
        payload["match_reason"] = "same_last_name"
        payload["already_requested"] = FamilyJoinRequest.objects.filter(
            requester_user=user, target_family=family,
            status=FamilyJoinRequest.Status.PENDING).exists()
        results.append(payload)
        if len(results) >= 5:
            break
    return results


def _notify_added_member(family, member):
    """WhatsApp invite for an adult added by number (family_invite
    template; they claim the record by OTP sign-in)."""
    if member.is_minor or not member.phone:
        return
    from apps.communications.providers import (
        button_payload,
        first_name,
        send_whatsapp,
    )

    joined = _joined_programs(family)
    program = joined[0] if joined else None
    # WhatsApp-off gates WhatsApp only (centrally); inbox still lands.
    try:
        send_whatsapp(
            member.phone, settings.WHATSAPP_FAMILY_INVITE_TEMPLATE,
            body=(f"Namaste {member.name}! You were added to "
                  f"{display_name(family.name)} on the Annalakshmi app. "
                  "Sign in with this mobile number to see it."),
            payload={"template_params": [first_name(member.name),
                                         first_name(family.name)],
                     "button_payloads": [
                         button_payload("family_invite", a, member.id)
                         for a in ("confirm", "stop")]},
            reference_type="family_member", reference_id=member.id,
            program=program, template_kind="family_invite")
    except Exception:
        pass


@transaction.atomic
def create_family_group(user, data):
    """Create/rename the default family into a named family group,
    optionally adding members. A member number already in another
    family stops the whole create with a prompt to join that
    existing family instead (one family per user, no silent pull)."""
    from apps.accounts.models import User

    state = get_state(user)
    d = derive(user, state)
    if d["pending_join_request"]:
        raise OnboardingError(
            "You already asked a family to join. Withdraw that "
            "request before creating a new family group.",
            "request_already_pending", status=409)
    if not d["needs_family_setup"]:
        raise OnboardingError(
            "Your family is already set up. Manage it from your "
            "family profile.", "family_already_setup", status=409)
    last = str(data.get("last_name") or state.last_name
               or d["last_name"] or "").strip()[:80]
    family_name = str(data.get("family_name") or "").strip()[:160]
    if not family_name:
        if not last:
            raise OnboardingError(
                "Enter your family last name.", "last_name_required")
        family_name = f"{last} family"
    if is_placeholder_family_name(family_name):
        raise OnboardingError(
            "Please enter your real family name.", "family_name_required")
    members = [] if data.get("skip_members") else list(
        data.get("members") or [])
    family = ensure_default_family(user)
    # Pre-check every number before writing anything.
    prepared = []
    for raw in members:
        if not isinstance(raw, dict):
            raise OnboardingError("Each member needs a name.",
                                  "member_name_required")
        name = str(raw.get("name") or "").strip()[:120]
        if not _real_name(name):
            raise OnboardingError("Each member needs a real name.",
                                  "member_name_required")
        is_minor = raw.get("is_minor")
        if not isinstance(is_minor, bool):
            raise OnboardingError("Choose Yes or No for Child under 18.",
                                  "minor_answer_required")
        phone = "" if is_minor else normalize_phone(raw.get("phone") or "")
        if phone and phone != normalize_phone(user.phone):
            existing = FamilyMember.objects.filter(
                phone=phone).select_related("family").first()
            other_user = User.objects.filter(phone=phone).first()
            if existing is not None and existing.family_id != family.id:
                raise OnboardingError(
                    "That number already belongs to "
                    f"{display_name(existing.family.name)}. Join that "
                    "existing family instead of adding the number "
                    "here, so each person stays in one family.",
                    "prompt_join_existing", status=409,
                    extra={"existing_family": privacy_family_payload(
                        existing.family),
                        "member_name": name})
            if existing is None and other_user is not None:
                raise OnboardingError(
                    "That number already has an Annalakshmi login. "
                    "Ask them to invite you to their family, or join "
                    "their existing family instead.",
                    "prompt_join_existing", status=409,
                    extra={"existing_family": None, "member_name": name})
        relationship = str(raw.get("relationship") or "").strip().lower()
        if relationship not in FamilyMember.Relationship.values:
            relationship = (FamilyMember.Relationship.CHILD if is_minor
                            else FamilyMember.Relationship.OTHER)
        prepared.append({"name": name, "phone": phone,
                         "is_minor": is_minor,
                         "relationship": relationship})
    family.name = family_name
    family.save(update_fields=["name", "updated_at"])
    added = []
    for item in prepared:
        if item["phone"] and family.members.filter(
                phone=item["phone"]).exists():
            continue
        if not item["phone"] and family.members.filter(
                name__iexact=item["name"]).exists():
            continue
        member = FamilyMember.objects.create(
            family=family, name=item["name"], phone=item["phone"],
            relationship=item["relationship"],
            is_minor_override=item["is_minor"],
            profile_details_source="family")
        added.append(member)
    state.family_mode = OnboardingState.FamilyMode.CREATED
    state.family_completed_at = timezone.now()
    state.family_skipped_at = None
    if last and not state.last_name:
        state.last_name = last
    state.save(update_fields=["family_mode", "family_completed_at",
                              "family_skipped_at", "last_name",
                              "updated_at"])
    for member in added:
        _notify_added_member(family, member)
    payload = state_payload(user)
    payload["members_added"] = len(added)
    return payload


def skip_family(user):
    """Skip family setup: keep the default one-member family,
    resumable later from Home/Profile."""
    state = get_state(user)
    family = ensure_default_family(user)
    if is_placeholder_family_name(family.name):
        last = state.last_name or _split_name(user.name)[1]
        if last:
            family.name = f"{last} family"
            family.save(update_fields=["name", "updated_at"])
    if not state.family_completed_at:
        state.family_mode = OnboardingState.FamilyMode.SKIPPED_DEFAULT
        state.family_skipped_at = timezone.now()
        state.save(update_fields=["family_mode", "family_skipped_at",
                                  "updated_at"])
    return state_payload(user)


# --- Invite links -----------------------------------------------------

def _hash_token(raw):
    return hashlib.sha256(str(raw).encode()).hexdigest()


def create_invite(user, family=None, program=None, invited_name="",
                  invited_phone=""):
    raw = secrets.token_urlsafe(32)
    invite = FamilyInvite.objects.create(
        family=family, program=program, token_hash=_hash_token(raw),
        invited_name=str(invited_name or "").strip()[:120],
        invited_phone_hash=phone_hash(invited_phone or ""),
        created_by=user,
        expires_at=timezone.now() + timedelta(
            days=FamilyInvite.EXPIRY_DAYS))
    return invite, raw


def invite_url(raw):
    base = (getattr(settings, "PUBLIC_INVITE_URL", "")
            or f"{settings.PUBLIC_BASE_URL.rstrip('/')}/invite")
    return f"{base.rstrip('/')}/family/{raw}"


def invite_created_payload(invite, raw):
    return {
        "id": str(invite.id),
        "kind": "family" if invite.family_id else "organizer",
        "token": raw,
        "url": invite_url(raw),
        "deep_link": f"annalakshmi://invite/family/{raw}",
        "expires_at": invite.expires_at.isoformat(),
        "invited_name": invite.invited_name,
        "family": (privacy_family_payload(invite.family)
                   if invite.family_id else None),
        "program": (program_payload(invite.program)
                    if invite.program_id else None),
    }


def resolve_invite(raw_token):
    if not raw_token or len(str(raw_token)) > 200:
        return None
    return (FamilyInvite.objects.select_related("family", "program")
            .filter(token_hash=_hash_token(raw_token)).first())


def invite_preview_payload(invite):
    """Public landing: program + family name/adult bubbles only."""
    program = invite.program
    if program is None and invite.family_id:
        joined = _joined_programs(invite.family)
        program = joined[0] if joined else None
    return {
        "kind": "family" if invite.family_id else "organizer",
        "status": invite.status,
        "expires_at": invite.expires_at.isoformat(),
        "invited_name": invite.invited_name,
        "program": program_payload(program) if program else None,
        "family": (privacy_family_payload(invite.family)
                   if invite.family_id else None),
    }


def _check_invite_usable(user, invite):
    if invite.status != "active":
        raise OnboardingError(
            "This invite link has expired or was already used. "
            "Please ask for a new link.",
            f"invite_{invite.status}", status=410,
            extra={"invite_status": invite.status})


def _invite_for_other_number(user, invite):
    """Forwarded invite: bound by number hash to someone else.
    Kamal, Dec 27 2026: ignore the invite part entirely and treat
    the opener as a fresh download -- never an error, never a
    join, and the invite stays live for its real recipient."""
    bound = invite.invited_phone_hash or (
        phone_hash(invite.invited_phone) if invite.invited_phone
        else "")
    return bool(bound) and bound != phone_hash(user.phone or "")


@transaction.atomic
def redeem_invite(user, invite):
    """Family invite: direct add, no approval. Organizer invite:
    join the program. Single-use: consumed only on success."""
    invite = FamilyInvite.objects.select_for_update(of=("self",)).select_related(
        "family", "program").get(pk=invite.pk)
    _check_invite_usable(user, invite)
    if _invite_for_other_number(user, invite):
        return {"ignored": True, "reason": "forwarded_invite"}
    state = get_state(user)
    family = _fresh_family(user)
    result = {"kind": "family" if invite.family_id else "organizer"}
    if invite.family_id:
        target = invite.family
        if family is not None and family.id != target.id:
            blocker = requester_blocker(user)
            if blocker is not None:
                raise OnboardingError(
                    "Your family already has another adult, so it "
                    "cannot be combined by an invite link. Ask an "
                    "organizer to merge the families.",
                    "established_family", status=409)
            from .merge import merge_families

            result["merge"] = merge_families(target, family, actor=user)
        ensure_member_connected(user, target, name=user.name)
        family = target
        state.family_mode = OnboardingState.FamilyMode.FAMILY_INVITE
        state.family_completed_at = timezone.now()
        state.family_skipped_at = None
        result["family"] = privacy_family_payload(target)
    else:
        family = ensure_default_family(user)
    program = invite.program
    if program is None and family is not None:
        joined = _joined_programs(family)
        program = joined[0] if joined else None
    if program is not None:
        _join_program(user, family, program, "invite_link",
                      via_invite=True)
        state.program_completed_at = timezone.now()
        state.program_skipped_at = None
        result["joined_program"] = program_payload(program, joined=True)
    invite.redeemed_by = user
    invite.redeemed_at = timezone.now()
    invite.save(update_fields=["redeemed_by", "redeemed_at",
                               "updated_at"])
    state.save(update_fields=[
        "family_mode", "family_completed_at", "family_skipped_at",
        "program_completed_at", "program_skipped_at", "updated_at"])
    return result


# --- Link context + confirmation ---------------------------------------

def set_context(user, data):
    """Store link context for the post-auth confirmation card.
    Nothing joins until confirm_context."""
    state = get_state(user)
    source = str(data.get("source") or "").strip()
    updates = {
        "context_program": None, "context_family": None,
        "context_family_invite": None, "context_signup_invite": None,
        "context_role": str(data.get("role") or "").strip()[:30],
        "context_matched_by": "link",
        "context_set_at": timezone.now(), "context_confirmed_at": None,
    }
    if data.get("family_invite_token"):
        invite = resolve_invite(data["family_invite_token"])
        if invite is None:
            raise OnboardingError("This invite link is not valid.",
                                  "invite_not_found", status=404)
        _check_invite_usable(user, invite)
        if _invite_for_other_number(user, invite):
            # Forwarded invite: ignore it, onboard as a download.
            for field, value in updates.items():
                setattr(state, field, value)
            state.source = OnboardingState.Source.APP
            state.context_matched_by = ""
            state.context_set_at = None
            state.save(update_fields=[*updates.keys(), "source",
                                      "updated_at"])
            payload = state_payload(user)
            payload["invite_ignored"] = True
            return payload
        updates["context_family_invite"] = invite
        updates["context_family"] = invite.family
        updates["context_program"] = invite.program
        updates["source"] = (
            OnboardingState.Source.FAMILY_INVITE if invite.family_id
            else OnboardingState.Source.ORGANIZER_INVITE)
    elif data.get("signup_invite_token"):
        from apps.shifts.invite_links import resolve_invite_link

        link = resolve_invite_link(data["signup_invite_token"])
        if link is None:
            raise OnboardingError("This invite link is not valid.",
                                  "link_not_found", status=404)
        if not link.is_active:
            raise OnboardingError(
                "This invite link has expired or reached its limit. "
                "Please ask the organizer for a new link.",
                f"link_{link.status}", status=410,
                extra={"link_status": link.status})
        updates["context_signup_invite"] = link
        updates["context_program"] = link.program
        updates["source"] = OnboardingState.Source.SIGNUP_INVITE
    elif data.get("program_slug"):
        from apps.programs.models import Program

        program = Program.objects.filter(
            slug=data["program_slug"], is_active=True).first()
        if program is None:
            raise OnboardingError("Unknown program.", "unknown_program",
                                  status=404)
        updates["context_program"] = program
        updates["source"] = (
            OnboardingState.Source.SOCIAL_LINK
            if source == OnboardingState.Source.SOCIAL_LINK
            else OnboardingState.Source.PROGRAM_LINK)
    else:
        raise OnboardingError(
            "Send a program_slug, family_invite_token, or "
            "signup_invite_token.", "context_required")
    for field, value in updates.items():
        setattr(state, field, value)
    state.save(update_fields=[*updates.keys(), "updated_at"])
    return state_payload(user)


def confirm_context(user, role=None, estimates=None):
    """The confirmation tap: join exactly what the card showed."""
    state = get_state(user)
    d = derive(user, state)
    if d["needs_name"]:
        raise OnboardingError(
            "Enter your first and last name first.", "name_required",
            status=409)
    if not d["confirmation"]:
        raise OnboardingError(
            "There is no invite or program link waiting to confirm.",
            "no_context", status=409)
    result = {}
    if state.context_family_invite_id:
        result.update(redeem_invite(user, state.context_family_invite))
    elif state.context_signup_invite_id:
        from apps.shifts.invite_links import (
            InviteLinkError,
            redeem_invite_link_row,
        )

        family = ensure_default_family(user)
        try:
            result["signup"] = redeem_invite_link_row(
                state.context_signup_invite, user, family,
                role=role or state.context_role or None, estimates=estimates)
        except InviteLinkError as exc:
            raise OnboardingError(exc.detail, exc.code,
                                  status=exc.status,
                                  extra=exc.extra) from None
        state.program_completed_at = timezone.now()
        state.program_skipped_at = None
        result["joined_program"] = program_payload(
            state.context_signup_invite.program, joined=True)
    elif state.context_program_id:
        payload = pick_program(user, state.context_program.slug)
        result["joined_program"] = payload["joined_program"]
    state.context_confirmed_at = timezone.now()
    state.save(update_fields=["context_confirmed_at",
                              "program_completed_at",
                              "program_skipped_at", "updated_at"])
    payload = state_payload(user)
    payload["confirmation_result"] = result
    return payload
