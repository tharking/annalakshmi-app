"""OTP lifecycle, volunteer-record claiming, and phone-number change.

Sign-in is phone + WhatsApp OTP only. A phone-only (non-user)
volunteer record is claimed on OTP signup with the same phone: the
record is linked to the new login, preserving family, memberships,
assignments and history. Claiming never merges silently:

- exactly one unlinked record and no claimed one -> claim it;
- record(s) already claimed by a different login -> no merge, the
  user proceeds as their own account, and a VolunteerClaimConflict is
  flagged for the involved programs' supervisors / global admin;
- several records share the phone (ambiguous) -> claim none, flag a
  conflict the same way;
- the user already belongs to a different family -> flag, no merge.

A signup link for program B (program_slug on OTP verify, or the
program join endpoint afterwards) adds B membership to the SAME
claimed family, so program A history is preserved.

Phone-number change (signed-in self-service): a WhatsApp OTP is sent
to the NEW number and must be verified before anything switches.
History/memberships/assignments stay with the account and family;
outstanding action links sent to the old number are revoked.
"""
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.providers import send_whatsapp
from apps.core.utils import normalize_phone

from .models import (
    OTPChallenge,
    PhoneChangeLog,
    User,
    VolunteerClaimConflict,
    VolunteerClaimEvent,
)


class OTPError(Exception):
    def __init__(self, message, status=400, retry_after=None, code=None):
        super().__init__(message)
        self.message, self.status, self.retry_after = message, status, retry_after
        self.code = code


def _valid_phone(raw_phone):
    phone = normalize_phone(raw_phone)
    if len(phone) < 8:
        raise OTPError("Enter a valid mobile number.", code="invalid_phone")
    return phone


def _check_cooldown(qs):
    latest = qs.first()
    cooldown = settings.OTP_RESEND_COOLDOWN_SECONDS
    if latest and (timezone.now() - latest.created_at).total_seconds() < cooldown:
        wait = int(cooldown - (timezone.now() - latest.created_at).total_seconds()) + 1
        raise OTPError(f"Please wait {wait}s before requesting another code.",
                       status=429, retry_after=wait, code="otp_cooldown")


def _issue_code(phone, purpose, program=None, user=None):
    """Create a hashed OTP challenge and WhatsApp the code to `phone`.

    Older unconsumed codes for the same phone+purpose are invalidated
    (for phone_change: the same user's, whatever number they asked
    for), so only the newest code ever works. In dev the console
    provider logs the message; no real message is sent.
    """
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OTPChallenge.objects.create(
        phone=phone, code_hash=make_password(code), purpose=purpose, user=user,
        expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
        max_attempts=settings.OTP_MAX_ATTEMPTS)
    stale = OTPChallenge.objects.filter(purpose=purpose, consumed_at__isnull=True)
    stale = stale.filter(user=user) if purpose == "phone_change" and user \
        else stale.filter(phone=phone)
    stale.exclude(pk=challenge.pk).update(consumed_at=timezone.now())
    brand = program.brand_name if program else "Annalakshmi"
    log = send_whatsapp(phone, settings.WHATSAPP_OTP_TEMPLATE,
                  body=f"Your {brand} code is {code}. It expires in "
                       f"{settings.OTP_EXPIRY_MINUTES} minutes.",
                  payload={"code": code}, reference_type="otp",
                  reference_id=challenge.id, program=program,
                  template_kind="otp")
    if getattr(log, "status", "") == "failed":
        # Never claim "code sent" when the provider failed (Dec 22,
        # 2026: Meta sent 0, app said sent). Delete the challenge so
        # retry is not cooldown-blocked; surface only the Meta error
        # code, never the code/token.
        challenge.delete()
        match = re.search(r'"code"\s*:\s*(\d+)', log.error or "")
        suffix = f" (Meta error {match.group(1)})" if match else ""
        raise OTPError(
            f"WhatsApp code could not be sent{suffix}. "
            "Please try again later.",
            status=502, code="whatsapp_send_failed")
    return challenge, code


def _check_code(challenge, code):
    """Verify a code against its challenge (expiry/attempts/single-use)."""
    if challenge is None:
        raise OTPError("No code requested for this number. Request a new code.",
                       code="no_code_requested")
    if challenge.is_expired:
        raise OTPError("That code has expired. Request a new code.",
                       code="code_expired")
    if challenge.attempts >= challenge.max_attempts:
        raise OTPError("Too many attempts. Request a new code.", status=429,
                       code="too_many_attempts")
    challenge.attempts += 1
    if not check_password(str(code).strip(), challenge.code_hash):
        challenge.save(update_fields=["attempts", "updated_at"])
        remaining = challenge.max_attempts - challenge.attempts
        raise OTPError(f"Incorrect code. {remaining} attempt(s) left.",
                       code="incorrect_code")
    challenge.consumed_at = timezone.now()
    challenge.save(update_fields=["attempts", "consumed_at", "updated_at"])


def request_otp(raw_phone, purpose="login", program=None):
    phone = _valid_phone(raw_phone)
    _check_cooldown(OTPChallenge.objects.filter(phone=phone, purpose=purpose))
    # Signup-link joins carry the program, so the code can come from
    # that program's WhatsApp account; returning-user login has no
    # program context and uses the env/default account.
    return _issue_code(phone, purpose, program=program)


def _flag_claim_conflict(phone, user, kind, members, detail):
    """Create/refresh one open conflict per (phone, user, kind), so
    repeated sign-ins do not spam supervisors. Visible to supervisors
    of the involved families' programs and to global admin."""
    from apps.programs.models import Program

    conflict, _ = VolunteerClaimConflict.objects.get_or_create(
        phone=phone, user=user, kind=kind,
        status=VolunteerClaimConflict.Status.OPEN,
        defaults={"detail": detail})
    conflict.members.set(members)
    family_ids = {m.family_id for m in members}
    conflict.programs.set(Program.objects.filter(
        memberships__family_id__in=family_ids).distinct())
    return conflict


def _name_mismatch(signup_name, record_name):
    """True when a supplied signup name shares no name token with the
    record (e.g. a recycled number claiming someone else's record).
    No signup name supplied = no mismatch signal."""
    def tokens(value):
        return {t for t in "".join(
            ch if ch.isalpha() else " " for ch in (value or "").lower()
        ).split() if len(t) > 1}

    signup, record = tokens(signup_name), tokens(record_name)
    return bool(signup and record and not (signup & record))


def _record_claim_event(user, member, phone, signup_name="",
                        whatsapp_opt_in_consent=False):
    """Claim visibility + supervisor notification + opt-in update.

    OTP proved phone ownership, so the claim already happened. The
    event (with name-mismatch / sensitive-history flags) is visible
    to the involved programs' supervisors, who are notified on
    WhatsApp (best-effort; console in dev) and can flag/revoke the
    claim link pending review. Claiming confirms WhatsApp opt-in,
    except an earlier opt-out stands unless the volunteer explicitly
    consented during signup.
    """
    from apps.communications.models import WhatsAppOptIn
    from apps.communications.optin import ensure_opt_in
    from apps.programs.models import Program

    family = member.family
    programs = list(Program.objects.filter(
        memberships__family=family).distinct())
    sensitive = bool(
        family.home_address
        or family.service_records.exists()
        or family.shift_offers.filter(
            status__in=["accepted", "completed"]).exists()
        or family.hosted_parties.exists())
    mismatch = _name_mismatch(signup_name, member.name)
    event = VolunteerClaimEvent.objects.create(
        member=member, family=family, user=user, phone=phone,
        signup_name=(signup_name or "")[:120], record_name=member.name,
        name_mismatch=mismatch, has_sensitive_history=sensitive,
        status=(VolunteerClaimEvent.Status.FLAGGED
                if mismatch and sensitive
                else VolunteerClaimEvent.Status.CLAIMED))
    event.programs.set(programs)
    for program in programs:
        ensure_opt_in(
            program, family, status=WhatsAppOptIn.Status.CONFIRMED,
            basis=("Claimed volunteer record via WhatsApp OTP with "
                   "explicit WhatsApp opt-in consent"
                   if whatsapp_opt_in_consent else
                   "Claimed volunteer record via WhatsApp OTP signup"),
            source="claim", recorded_by=user,
            volunteer_action=bool(whatsapp_opt_in_consent))
    if whatsapp_opt_in_consent:
        from apps.communications.models import WhatsAppPhoneSuppression

        WhatsAppPhoneSuppression.objects.filter(phone=phone).delete()
    # Notify supervisors (notification log via send_whatsapp; body
    # carries no history/profile contents).
    from apps.programs.models import ProgramSupervisor

    supervisors = ProgramSupervisor.objects.filter(
        program__in=programs, is_active=True).select_related(
        "user", "program")
    seen = set()
    for supervision in supervisors:
        if supervision.user_id in seen or supervision.user_id == user.id:
            continue
        seen.add(supervision.user_id)
        flag = (" Name mismatch with sensitive history — please review."
                if event.needs_review else "")
        try:
            from apps.communications.providers import (
                first_name,
                template_param_text,
            )

            body = (f"{family.name} claimed their volunteer record "
                    f"in {supervision.program.name} by signing in "
                    f"with their phone.{flag}")
            send_whatsapp(
                supervision.user.phone or "", "",
                body=body,
                payload={"template_params": [
                    first_name(supervision.user.name),
                    template_param_text(body)]},
                user=supervision.user, reference_type="claim_event",
                reference_id=event.id, program=supervision.program,
                template_kind="organizer_alert",
                dedupe_key=f"claim_event:{event.id}:"
                           f"{supervision.user_id}")
        except Exception:  # notification must never break signup
            pass
    return event


def _claim_volunteer_record(user, phone, signup_name="",
                            whatsapp_opt_in_consent=False):
    """Link an unclaimed phone-only volunteer record to this login.

    Returns (claimed_member_or_None, conflict_or_None). Never merges:
    see module docstring for the conflict cases. The non-user path is
    untouched when nobody claims: assignments, party hosting and
    history keep working through the family record either way.
    """
    from apps.families.models import FamilyMember

    members = list(FamilyMember.objects.filter(phone=phone)
                   .select_related("family", "user").order_by("created_at"))
    if any(m.user_id == user.id for m in members):
        return None, None  # already claimed by this login; normal sign-in
    own_member = FamilyMember.objects.filter(user=user).first()
    if own_member is not None:
        if members:
            return None, _flag_claim_conflict(
                phone, user, VolunteerClaimConflict.Kind.ALREADY_HAS_FAMILY,
                members,
                "This login already belongs to another family, so the "
                "volunteer record(s) with this phone were not merged.")
        return None, None
    # Children under 18 never claim (and are never claimed): a
    # minor record sharing a parent's number must not become a
    # login identity. Adult records on the same number still can.
    minor_members = [m for m in members if m.is_minor]
    adult_members = [m for m in members if not m.is_minor]
    if minor_members and not adult_members:
        return None, _flag_claim_conflict(
            phone, user, VolunteerClaimConflict.Kind.MINOR_RECORD,
            minor_members,
            "This phone is on a child-under-18 record, which cannot "
            "be claimed by a login. An organizer can check the "
            "family record.")
    members = adult_members
    unlinked = [m for m in members if m.user_id is None]
    claimed_by_other = [m for m in members if m.user_id is not None]
    if len(unlinked) == 1 and not claimed_by_other:
        member = unlinked[0]
        member.user = user
        member.phone_verified = True
        member.save(update_fields=["user", "phone_verified", "updated_at"])
        if not user.name and member.name:
            user.name = member.name
            user.save(update_fields=["name", "updated_at"])
        _record_claim_event(user, member, phone, signup_name=signup_name,
                            whatsapp_opt_in_consent=whatsapp_opt_in_consent)
        return member, None
    if members:
        kind = (VolunteerClaimConflict.Kind.ALREADY_CLAIMED
                if claimed_by_other and not unlinked
                else VolunteerClaimConflict.Kind.AMBIGUOUS_MULTIPLE)
        detail = ("Volunteer record(s) with this phone are already "
                  "claimed by a different login; not merged."
                  if kind == VolunteerClaimConflict.Kind.ALREADY_CLAIMED
                  else "Several volunteer records share this phone; "
                       "none was auto-claimed.")
        return None, _flag_claim_conflict(phone, user, kind, members, detail)
    return None, None


def _join_program_from_signup(user, program, shelter_slug=None):
    """Signup-link join for a claimed/existing family: add this
    program's membership to the SAME family, preserving history in
    every other program. Signup never maps the family to a shelter:
    a legacy shelter_slug is accepted for compatibility and ignored
    (no shelter mapping, no preferred shelter change; an organizer
    sets the main shelter for auto-scheduling). No family yet ->
    no-op (family registration with program_slug creates the
    membership)."""
    from apps.core.permissions import get_user_family
    from apps.programs.models import ProgramMembership

    family = get_user_family(user)
    if family is None or program is None:
        return None
    membership, _ = ProgramMembership.objects.update_or_create(
        program=program, family=family,
        defaults={"status": ProgramMembership.Status.ACTIVE,
                  "joined_via": "signup_link", "added_by": user})
    from apps.communications.models import WhatsAppOptIn
    from apps.communications.optin import ensure_opt_in

    ensure_opt_in(program, family, status=WhatsAppOptIn.Status.CONFIRMED,
                  basis="Joined via signup link after WhatsApp OTP "
                        "verification",
                  source="signup", recorded_by=user)
    return membership


def verify_otp_detailed(raw_phone, code, purpose="login", program=None,
                        shelter_slug=None, signup_name="",
                        whatsapp_opt_in_consent=False):
    """Verify a login OTP; claim/join as documented. Returns a dict."""
    phone = normalize_phone(raw_phone)
    challenge = OTPChallenge.objects.filter(
        phone=phone, purpose=purpose, consumed_at__isnull=True).first()
    _check_code(challenge, code)
    user, created = User.objects.get_or_create(phone=phone)
    user.phone_verified_at = timezone.now()
    user.last_login = timezone.now()
    user.save(update_fields=["phone_verified_at", "last_login", "updated_at"])
    claimed_member, conflict = (None, None)
    joined_program_slug = None
    if purpose == "login":
        # OTP proves phone ownership; claim a pre-registered phone-only
        # volunteer record instead of duplicating it (or flag why not).
        claimed_member, conflict = _claim_volunteer_record(
            user, phone, signup_name=signup_name,
            whatsapp_opt_in_consent=whatsapp_opt_in_consent)
        if program is not None and _join_program_from_signup(
                user, program, shelter_slug=shelter_slug) is not None:
            joined_program_slug = program.slug
    token, _ = Token.objects.get_or_create(user=user)
    from apps.core.permissions import get_user_family

    family = get_user_family(user)
    if purpose == "login" and family is None:
        # Family is the unit: every number starts as a one-person
        # family. Organizer-only logins (supervisor/coordinator with
        # no volunteer family) are not forced into one.
        from apps.programs.models import ProgramSupervisor
        from apps.shelters.models import CoordinatorAssignment
        organizer_only = (
            ProgramSupervisor.objects.filter(user=user, is_active=True).exists()
            or CoordinatorAssignment.objects.filter(user=user).exists())
        from apps.families.models import FamilyMember as _FM
        if not organizer_only and not _FM.objects.filter(phone=phone).exists():
            from apps.core.utils import is_placeholder_person_name
            from apps.families.models import Family, FamilyMember

            # A real signup name names the one-person family; with
            # none, the placeholder stays ONLY as a prompt marker
            # (profile_setup_reasons family_name/name) until
            # onboarding saves the real family name.
            real_name = "" if is_placeholder_person_name(signup_name) \
                else str(signup_name or "").strip()
            if real_name and is_placeholder_person_name(user.name):
                user.name = real_name[:120]
                user.save(update_fields=["name", "updated_at"])
            family = Family.objects.create(
                name=user.name or "My family", created_by=user)
            FamilyMember.objects.create(
                family=family, user=user, name=user.name or "Me",
                relationship=FamilyMember.Relationship.SELF,
                phone=phone, phone_verified=True, is_primary=True)
            if program is not None:
                _join_program_from_signup(user, program,
                                          shelter_slug=shelter_slug)
                joined_program_slug = program.slug
    if purpose == "login" and family is not None:
        # Signing in with a WhatsApp code is opted in (Kamal,
        # Dec 23 2026), for every program the family belongs to.
        # An existing opt-out (STOP/LEAVE/profile toggle off) is
        # never overridden by sign-in: ensure_opt_in guards it and
        # a STOP suppression blocks it too.
        from apps.communications.models import WhatsAppOptIn
        from apps.communications.optin import ensure_opt_in
        from apps.programs.models import Program

        for prog in Program.objects.filter(
                memberships__family=family).distinct():
            ensure_opt_in(
                prog, family, status=WhatsAppOptIn.Status.CONFIRMED,
                basis="Signed in with a WhatsApp code",
                source="signin", recorded_by=user)
    return {"user": user, "token": token, "created": created,
            "claimed_volunteer_record": claimed_member is not None,
            "claim_conflict": conflict is not None,
            "family_id": str(family.id) if family else None,
            "joined_program_slug": joined_program_slug}


def verify_otp(raw_phone, code, purpose="login", program=None,
               shelter_slug=None):
    result = verify_otp_detailed(raw_phone, code, purpose=purpose,
                                 program=program, shelter_slug=shelter_slug)
    return result["user"], result["token"], result["created"]


# --- Phone-number change (signed-in self-service) ----------------------

def resolve_user_program(user, program_slug=None):
    """Which program's WhatsApp account sends a self-service code.

    Explicit program_slug (signup link / app program context) wins and
    must name an active program; otherwise the user's first active
    volunteer membership, then a program they supervise; otherwise
    None, which sends from the env/default account (console in dev).
    """
    from apps.programs.models import (
        Program,
        ProgramMembership,
        ProgramSupervisor,
    )

    if program_slug:
        program = Program.objects.filter(slug=program_slug, is_active=True).first()
        if program is None:
            raise OTPError("Unknown program.", code="unknown_program")
        return program
    from apps.core.permissions import get_user_family

    family = get_user_family(user)
    if family is not None:
        membership = family.program_memberships.filter(
            status=ProgramMembership.Status.ACTIVE).select_related(
            "program").order_by("created_at").first()
        if membership is not None:
            return membership.program
    supervision = ProgramSupervisor.objects.filter(
        user=user, is_active=True).select_related("program").first()
    return supervision.program if supervision else None


def _check_new_phone_available(user, new_phone):
    """Reject a switch that would merge identities (409, no merge)."""
    from apps.families.models import FamilyMember

    if new_phone == user.phone:
        raise OTPError("That is already your number.", code="same_phone")
    if User.objects.filter(phone=new_phone).exclude(pk=user.pk).exists():
        raise OTPError("That number already belongs to another account.",
                       status=409, code="phone_taken_by_user")
    own_member = FamilyMember.objects.filter(user=user).first()
    clash = FamilyMember.objects.filter(phone=new_phone).exclude(
        pk=own_member.pk if own_member else None).first()
    if clash is not None:
        if clash.user_id is not None:
            raise OTPError(
                "That number is already claimed by another volunteer. "
                "Ask an organizer to resolve it.",
                status=409, code="phone_taken_by_volunteer")
        raise OTPError(
            "That number belongs to an unclaimed volunteer record. "
            "Ask an organizer to resolve it before switching.",
            status=409, code="phone_taken_by_volunteer")


def request_phone_change(user, raw_new_phone, program=None):
    """Send a WhatsApp OTP to the NEW number; nothing switches yet."""
    new_phone = _valid_phone(raw_new_phone)
    _check_new_phone_available(user, new_phone)
    # Rate limits: per new number and per account (same cooldown as
    # login OTP), so codes cannot be sprayed at arbitrary numbers.
    _check_cooldown(OTPChallenge.objects.filter(
        phone=new_phone, purpose="phone_change"))
    _check_cooldown(OTPChallenge.objects.filter(
        user=user, purpose="phone_change"))
    return _issue_code(new_phone, "phone_change", program=program, user=user)


def verify_phone_change(user, code, program=None):
    """Verify the code sent to the new number and switch atomically.

    Keeps user/family/memberships/assignments/history; updates the
    linked member (and primary-contact) phone; revokes outstanding
    action links for the family; writes an audit log and notifies
    both numbers. The old number no longer signs in to this account.
    """
    challenge = OTPChallenge.objects.filter(
        user=user, purpose="phone_change", consumed_at__isnull=True).first()
    if challenge is None:
        raise OTPError("No phone change requested. Request a code first.",
                       code="no_code_requested")
    new_phone = challenge.phone
    # Re-check before consuming: if the number was taken since the
    # request, fail with 409 and leave the code unconsumed.
    _check_new_phone_available(user, new_phone)
    _check_code(challenge, code)
    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=user.pk)
        _check_new_phone_available(locked, new_phone)
        old_phone = locked.phone
        locked.phone = new_phone
        locked.phone_verified_at = timezone.now()
        locked.save(update_fields=["phone", "phone_verified_at", "updated_at"])
        user.phone = new_phone
        user.phone_verified_at = locked.phone_verified_at

        from apps.core.permissions import get_user_family
        from apps.families.models import FamilyMember

        family = get_user_family(locked)
        # Member phone follows the login: the linked member record,
        # or (no linked record) the primary contact still showing the
        # old number. One row only, so the per-family phone
        # uniqueness constraint can never clash.
        member = FamilyMember.objects.filter(user=locked).first()
        if member is None and family is not None:
            member = family.members.filter(
                is_primary=True, phone=old_phone).first()
        if member is not None and member.phone != new_phone:
            member.phone = new_phone
            member.phone_verified = True
            member.save(update_fields=["phone", "phone_verified", "updated_at"])
        revoked = 0
        if family is not None:
            from apps.shifts.models import VolunteerActionToken

            revoked = VolunteerActionToken.objects.filter(
                family=family, revoked_at__isnull=True,
                expires_at__gt=timezone.now()).update(
                revoked_at=timezone.now(), updated_at=timezone.now())
        # Any other outstanding codes tied to the old identity die too.
        OTPChallenge.objects.filter(
            purpose="login", phone=old_phone,
            consumed_at__isnull=True).update(consumed_at=timezone.now())
        OTPChallenge.objects.filter(
            user=locked, purpose="phone_change",
            consumed_at__isnull=True).update(consumed_at=timezone.now())
        log = PhoneChangeLog.objects.create(
            user=locked, old_phone=old_phone, new_phone=new_phone,
            family=family, revoked_action_links=revoked)
    # Notify both numbers (best-effort; console in dev). The old-number
    # notice is the security signal if the switch was not expected.
    for phone, body in (
            (new_phone, "Your Annalakshmi number is now this number. "
                        "Your shifts and history are unchanged."),
            (old_phone, "Your Annalakshmi number was changed to a new "
                        "number. If this was not you, contact your "
                        "organizer.")):
        try:
            from apps.communications.providers import (
                first_name,
                template_param_text,
            )

            send_whatsapp(
                phone, "", body=body,
                payload={"template_params": [
                    first_name(getattr(user, "name", "")),
                    template_param_text(body)]},
                user=user, reference_type="phone_change",
                reference_id=log.id, program=program,
                template_kind="account_update",
                dedupe_key=f"phone_change:{log.id}:{phone}")
        except Exception:  # notification must never undo the switch
            pass
    return {"old_phone": old_phone, "new_phone": new_phone,
            "revoked_action_links": revoked, "log_id": str(log.id)}
