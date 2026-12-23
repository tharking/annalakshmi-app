"""WhatsApp opt-in policy.

Policy (Kamal, Dec 23 2026): WhatsApp is how volunteers sign in, so
consent is not an organizer workflow. Signing in with a WhatsApp
code is opted in. A family an organizer adds gets the welcome
message (YES/MANUAL/LEAVE/STOP); no opt-out after the welcome is
opted in. The family itself can turn WhatsApp messages off/on in
its profile. Organizers never record or edit consent in the app;
the record/audit below stays for enforcement and history.

Enforcement for business-initiated shift/offer/reminder messages:
- ``opted_out`` (STOP/LEAVE/profile toggle off, or a phone-level
  STOP suppression): always blocked. STOP protection is absolute:
  no organizer action, sign-in, or welcome overrides it; only the
  volunteer (START reply, profile toggle on, claim + explicit
  consent) clears it.
- ``confirmed`` / ``attested`` / welcome sent with no opt-out /
  a login member (signed in via WhatsApp OTP): allowed.
- ``unknown`` with no welcome yet and no login: blocked for shift
  messages until the welcome goes out (the welcome itself is the
  opt-in notice and may be sent to ``unknown`` families).
- ``confirmation_required`` strictness (legacy program setting):
  only confirmed / login / welcome-no-opt-out families receive
  shift messages; attested-only is blocked.
- OTP login codes are user-initiated authentication and never pass
  through here.
"""
from django.db.models import Q
from django.utils import timezone

from apps.core.utils import mask_phone, normalize_phone

from .models import (
    WhatsAppOptIn,
    WhatsAppOptInEvent,
    WhatsAppPhoneSuppression,
    WhatsAppSendBatchItem,
)

# Offered as the easy/default basis on existing-volunteer uploads;
# the supervisor confirms it (or replaces it) and is recorded as the
# attester. Omitting any basis leaves the status ``unknown``.
DEFAULT_ATTESTATION_BASIS = (
    "Existing volunteer agreed to WhatsApp coordination "
    "(supervisor attestation)")

STOP_KEYWORDS = {"STOP", "UNSUBSCRIBE", "OPT OUT", "OPTOUT", "END", "QUIT"}
START_KEYWORDS = {"START", "UNSTOP", "OPT IN", "OPTIN"}
# Welcome-message reply keywords (also offered as template buttons):
# YES = stay in the program (auto-scheduling stays off unless an
# organizer enabled it), MANUAL = auto-scheduling off/opt-out only
# (manual shift picking, confirmations/reminders kept), LEAVE =
# program opt-out entirely. STOP = program opt-out + no business
# messages (WhatsApp policy).
YES_KEYWORDS = {"YES", "STAY"}
MANUAL_KEYWORDS = {"MANUAL", "MANUAL ONLY", "MANUAL-ONLY"}
LEAVE_KEYWORDS = {"LEAVE", "LEAVE PROGRAM"}


class OptInError(Exception):
    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def strictness_for(program):
    """Per-program strictness; attestation_allowed unless tightened."""
    if program is None:
        return "attestation_allowed"
    from apps.programs.models import ProgramChannelConfig

    config = ProgramChannelConfig.objects.filter(program=program).first()
    return (config.whatsapp_opt_in_strictness if config
            else "attestation_allowed")


def is_suppressed(phone, program=None):
    phone = normalize_phone(phone or "")
    if not phone:
        return False
    qs = WhatsAppPhoneSuppression.objects.filter(phone=phone)
    if program is not None:
        qs = qs.filter(Q(program=program) | Q(program__isnull=True))
    return qs.exists()


def get_opt_in(program, family):
    if program is None or family is None:
        return None
    return WhatsAppOptIn.objects.filter(program=program, family=family).first()


def _apply(record, status, basis, source, recorded_by):
    """Transition a record + write the audit event. Caller checks the
    opted-out guard; this is the single write path."""
    from_status = record.status if record.pk else ""
    now = timezone.now()
    record.status = status
    record.basis = basis or ""
    record.source = source or ""
    record.recorded_by = recorded_by
    record.recorded_at = now
    if status == WhatsAppOptIn.Status.OPTED_OUT:
        record.opted_out_at = now
    elif from_status == WhatsAppOptIn.Status.OPTED_OUT:
        record.opted_out_at = None
    record.save()
    WhatsAppOptInEvent.objects.create(
        opt_in=record, from_status=from_status, to_status=status,
        basis=record.basis, source=record.source, recorded_by=recorded_by)
    return record


def ensure_opt_in(program, family, status=None, basis="", source="",
                  recorded_by=None, volunteer_action=False):
    """Create/update the opt-in record for a family in a program.

    ``status=None`` means "no basis supplied": create an ``unknown``
    record if none exists, never downgrade an existing one. An
    existing ``opted_out`` is never overridden unless
    ``volunteer_action=True`` (START / claim + explicit consent).
    Returns (record_or_None, applied_bool).
    """
    if program is None or family is None:
        return None, False
    record = get_opt_in(program, family)
    if status is None:
        if record is None:
            record = WhatsAppOptIn(program=program, family=family)
            _apply(record, WhatsAppOptIn.Status.UNKNOWN, "", source,
                   recorded_by)
            return record, True
        return record, False
    if status in (WhatsAppOptIn.Status.ATTESTED,
                  WhatsAppOptIn.Status.CONFIRMED) and not (basis or "").strip():
        # No basis, no opt-in: attestation must say why.
        return ensure_opt_in(program, family, status=None, source=source,
                             recorded_by=recorded_by)
    if record is not None and \
            record.status == WhatsAppOptIn.Status.OPTED_OUT and \
            status != WhatsAppOptIn.Status.OPTED_OUT and \
            not volunteer_action:
        # A program opt-out via LEAVE (not STOP) may be reversed by a
        # supervisor re-adding the volunteer with a recorded
        # attestation basis. A STOP opt-out never can.
        if not (record.source == "inbound_leave" and basis
                and source.startswith("supervisor")):
            return record, False
    # A phone-level STOP suppression likewise blocks supervisor
    # attestation for the family's contact phone(s).
    if status != WhatsAppOptIn.Status.OPTED_OUT and not volunteer_action:
        phones = [m.phone for m in family.members.all() if m.phone]
        if any(is_suppressed(phone, program) for phone in phones):
            if record is None:
                record = WhatsAppOptIn(program=program, family=family)
                _apply(record, WhatsAppOptIn.Status.OPTED_OUT,
                       "Phone replied STOP on WhatsApp", "inbound_stop",
                       None)
            return record, False
    if record is None:
        record = WhatsAppOptIn(program=program, family=family)
    _apply(record, status, basis, source, recorded_by)
    return record, True


def record_supervisor_opt_in(program, family, status, basis, actor):
    """Supervisor records an attested / volunteer-confirmed opt-in, or
    an opt-out the volunteer asked for. Basis + audit are mandatory;
    an existing opt-out can never be overridden here — only the
    volunteer can re-opt-in (START / confirm link / claim+consent).
    Raises OptInError; returns the record."""
    if status not in WhatsAppOptIn.Status.values:
        raise OptInError(
            f"status must be one of {WhatsAppOptIn.Status.values}.",
            code="invalid_status")
    if status == WhatsAppOptIn.Status.UNKNOWN:
        raise OptInError("Record attested, confirmed, or opted_out; "
                         "unknown is the absence of a basis.",
                         code="invalid_status")
    if not (basis or "").strip():
        raise OptInError(
            "A basis is required (e.g. 'existing volunteer agreed to "
            "WhatsApp coordination', or how the volunteer confirmed).",
            code="basis_required")
    record = get_opt_in(program, family)
    if status != WhatsAppOptIn.Status.OPTED_OUT:
        if record is not None and \
                record.status == WhatsAppOptIn.Status.OPTED_OUT and \
                record.source != "inbound_leave":
            raise OptInError(
                "This volunteer opted out on WhatsApp. An organizer "
                "cannot override that; they must re-opt-in themselves "
                "(reply START, use a confirm link, or claim their "
                "record with explicit consent).",
                status=409, code="opted_out_cannot_override")
        phones = [m.phone for m in family.members.all() if m.phone]
        if any(is_suppressed(phone, program) for phone in phones):
            raise OptInError(
                "This phone replied STOP on WhatsApp. An organizer "
                "cannot override that; the volunteer must reply START "
                "or claim their record with explicit consent.",
                status=409, code="opted_out_cannot_override")
    was_leave = record is not None and \
        record.status == WhatsAppOptIn.Status.OPTED_OUT and \
        record.source == "inbound_leave"
    record, applied = ensure_opt_in(
        program, family, status=status, basis=basis.strip(),
        source="supervisor_record", recorded_by=actor)
    if applied and status != WhatsAppOptIn.Status.OPTED_OUT:
        if was_leave:
            _set_membership_active(program, family, True, actor,
                                   "supervisor_readd")
        send_welcome(program, family)
    if not applied:  # pragma: no cover - guarded above
        raise OptInError("Opt-in could not be recorded.",
                         status=409, code="opted_out_cannot_override")
    if status == WhatsAppOptIn.Status.OPTED_OUT:
        _set_membership_active(program, family, False, actor,
                               "supervisor_recorded_opt_out")
        primary = family.members.filter(is_primary=True).exclude(
            phone="").first() or family.members.exclude(phone="").first()
        if primary is not None:
            WhatsAppPhoneSuppression.objects.get_or_create(
                phone=normalize_phone(primary.phone), program=program,
                defaults={"reason": "supervisor_recorded_opt_out"})
    return record


def family_has_login(family):
    return family.members.filter(user__isnull=False).exists()


def can_send_business_message(program, family, phone="", welcome=False):
    """(allowed, reason, record) for a shift/offer/reminder message.

    ``reason`` is a stable code for the blocked NotificationLog:
    opted_out | opt_in_unknown | opt_in_confirmation_required.
    With ``welcome=True`` this checks the welcome message itself:
    it is the opt-in notice, so an ``unknown`` family may receive
    it (opted-out / STOP-suppressed never may).
    """
    record = get_opt_in(program, family)
    if phone and is_suppressed(phone, program):
        return False, "opted_out", record
    status = record.status if record else WhatsAppOptIn.Status.UNKNOWN
    if status == WhatsAppOptIn.Status.OPTED_OUT:
        return False, "opted_out", record
    if status == WhatsAppOptIn.Status.CONFIRMED:
        return True, "", record
    # Signed in via WhatsApp OTP, or welcome sent and no opt-out:
    # opted in, whatever the stored basis status says.
    if family_has_login(family):
        return True, "", record
    if record is not None and record.intro_sent_at is not None:
        return True, "", record
    if status == WhatsAppOptIn.Status.ATTESTED:
        if strictness_for(program) == "confirmation_required":
            return False, "opt_in_confirmation_required", record
        return True, "", record
    if welcome and strictness_for(program) != "confirmation_required":
        return True, "", record
    return False, "opt_in_unknown", record


def whatsapp_messages_enabled(program, family):
    """Family-profile toggle state: on unless the family opted out
    (STOP/LEAVE/profile off) or a phone is STOP-suppressed.
    Sign-in and welcome-no-opt-out both mean on."""
    record = get_opt_in(program, family)
    if record is not None and \
            record.status == WhatsAppOptIn.Status.OPTED_OUT:
        return False
    member, _ = adult_contact(family)
    if member is not None and is_suppressed(member.phone, program):
        return False
    return True


def set_family_whatsapp_messages(program, family, enabled, actor):
    """The family turns its own WhatsApp messages off/on (profile
    toggle). Off records an opt-out (membership stays; auto-
    scheduling turns off too) and suppresses the adult phones.
    On is the volunteer's own re-opt-in: it clears suppressions
    (including a STOP) and reactivates the membership. Returns
    the record."""
    if enabled:
        phones = [normalize_phone(m.phone) for m in family.members.all()
                  if m.phone and not m.is_minor]
        WhatsAppPhoneSuppression.objects.filter(
            phone__in=phones).filter(
                Q(program=program) | Q(program__isnull=True)).delete()
        record, _ = ensure_opt_in(
            program, family, status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Family turned WhatsApp messages on in their profile",
            source="family_profile", recorded_by=actor,
            volunteer_action=True)
        _set_membership_active(program, family, True, actor,
                               "family_profile_on")
        if record is not None and record.intro_sent_at is None:
            send_welcome(program, family)
        return record
    record, _ = ensure_opt_in(
        program, family, status=WhatsAppOptIn.Status.OPTED_OUT,
        basis="Family turned WhatsApp messages off in their profile",
        source="family_profile", recorded_by=actor,
        volunteer_action=True)
    if record is not None:
        record.intro_sent_at = None
        record.save(update_fields=["intro_sent_at", "updated_at"])
    for member in family.members.all():
        if member.phone and not member.is_minor:
            WhatsAppPhoneSuppression.objects.get_or_create(
                phone=normalize_phone(member.phone), program=program,
                defaults={"reason": "family_profile_off"})
    set_auto_scheduling_opt_out(program, family, True, "family_profile",
                                recorded_by=actor,
                                basis="WhatsApp messages turned off")
    return record


def _welcome_batch_state(program, family):
    item = WhatsAppSendBatchItem.objects.filter(
        batch__program=program, family=family).select_related(
        "batch", "chunk").order_by("-created_at").first()
    if item is None:
        return None
    return {"batch_id": str(item.batch_id),
            "batch_status": item.batch.status,
            "chunk_number": item.chunk.number if item.chunk_id else None,
            "welcome_status": item.status,
            "outcome": item.outcome,
            "cleanup_marked": item.cleanup_marked}


def opt_in_payload(program, family):
    """Supervisor-visible opt-in fields for volunteer lists.

    Also carries the auto-scheduling state (mode, organizer-set main
    shelter, currently offered Sunday, one-week eligibility date)
    so organizer detail and the auto/manual endpoint read one shape.
    """
    from apps.shifts.services import auto_scheduling_payload

    auto = auto_scheduling_payload(program, family)
    record = get_opt_in(program, family)
    if record is None:
        status = ("confirmed" if family_has_login(family) else "unknown")
        return {"status": status, "basis": "", "source": "",
                "recorded_by_name": None,
                "recorded_by_phone": None, "recorded_at": None,
                "opted_out_at": None, "intro_sent_at": None,
                # No record = never explicitly enabled: off.
                "auto_scheduling_enabled": False,
                "auto_scheduling_requested": False,
                "auto_scheduling_requested_at": None,
                "auto_scheduling_opted_out": True,
                "scheduling_mode": "manual_only",
                "welcome_batch": _welcome_batch_state(program, family),
                "strictness": strictness_for(program), **auto}
    return {
        "status": record.status, "basis": record.basis,
        "source": record.source,
        # Who recorded it, without handing every organizer the
        # recorder's raw phone number.
        "recorded_by_name": (record.recorded_by.name
                             if record.recorded_by_id else None),
        "recorded_by_phone": (mask_phone(record.recorded_by.phone)
                              if record.recorded_by_id else None),
        "recorded_at": record.recorded_at.isoformat()
        if record.recorded_at else None,
        "opted_out_at": record.opted_out_at.isoformat()
        if record.opted_out_at else None,
        "intro_sent_at": record.intro_sent_at.isoformat()
        if record.intro_sent_at else None,
        "auto_scheduling_enabled": bool(
            record.auto_scheduling_enabled
            and not record.auto_scheduling_opted_out),
        "auto_scheduling_requested": bool(
            record.auto_scheduling_requested_at
            and not (record.auto_scheduling_enabled
                     and not record.auto_scheduling_opted_out)),
        "auto_scheduling_requested_at": (
            record.auto_scheduling_requested_at.isoformat()
            if record.auto_scheduling_requested_at else None),
        # Effective off state (not enabled, or opted out) so older
        # clients never display a default-off family as "auto".
        "auto_scheduling_opted_out": not (
            record.auto_scheduling_enabled
            and not record.auto_scheduling_opted_out),
        "scheduling_mode": (
            "auto" if record.auto_scheduling_enabled
            and not record.auto_scheduling_opted_out
            else "manual_only"),
        "auto_scheduling_changed_at":
        record.auto_scheduling_changed_at.isoformat()
        if record.auto_scheduling_changed_at else None,
        "auto_scheduling_source": record.auto_scheduling_source,
        "welcome_batch": _welcome_batch_state(program, family),
        "strictness": strictness_for(program),
        **auto,
    }


def _set_membership_active(program, family, active, actor, source):
    """Program opt-out removes/inactivates the membership; rejoin
    reactivates it. Audit-logged on the opt-in event trail."""
    from apps.programs.models import ProgramMembership

    membership = ProgramMembership.objects.filter(
        program=program, family=family).first()
    if membership is None:
        if not active:
            return None
        membership = ProgramMembership.objects.create(
            program=program, family=family,
            status=ProgramMembership.Status.ACTIVE,
            joined_via=source, added_by=actor)
    else:
        new_status = (ProgramMembership.Status.ACTIVE if active
                      else ProgramMembership.Status.REMOVED)
        if membership.status != new_status:
            membership.status = new_status
            membership.save(update_fields=["status", "updated_at"])
    record = get_opt_in(program, family)
    if record is not None:
        WhatsAppOptInEvent.objects.create(
            opt_in=record, kind=WhatsAppOptInEvent.Kind.PROGRAM,
            from_status="active" if not active else "removed",
            to_status="active" if active else "removed",
            basis=source, source=source, recorded_by=actor)
    return membership


def set_auto_scheduling_opt_out(program, family, opted_out, source,
                                recorded_by=None, basis=""):
    """Scheduling toggle, timestamped + audited.

    Auto-scheduling is off by default. An organizer action
    (source="supervisor_record", with a main shelter) or the
    family itself (source="family_self", only when an
    organizer-set main shelter already exists; enforced by the
    endpoint) enables it. A volunteer YES/START
    (opted_out=False, inbound source) only clears a MANUAL
    opt-out; it never enables auto-scheduling. opted_out=True
    (MANUAL reply, organizer off, or family off) disables it
    and clears any pending main-shelter request. Never touches
    WhatsApp opt-in status or program membership.
    """
    record = get_opt_in(program, family)
    if record is None:
        record, _ = ensure_opt_in(program, family, status=None,
                                  source=source, recorded_by=recorded_by)
    was_enabled = bool(record.auto_scheduling_enabled
                       and not record.auto_scheduling_opted_out)
    before = (record.auto_scheduling_enabled,
              record.auto_scheduling_opted_out,
              record.auto_scheduling_requested_at)
    if opted_out:
        record.auto_scheduling_enabled = False
        record.auto_scheduling_opted_out = True
        record.auto_scheduling_requested_at = None
    else:
        record.auto_scheduling_opted_out = False
        if source in ("supervisor_record", "family_self"):
            record.auto_scheduling_enabled = True
            record.auto_scheduling_requested_at = None
    is_enabled = bool(record.auto_scheduling_enabled
                      and not record.auto_scheduling_opted_out)
    # Persist on any stored-flag change (including YES clearing a
    # MANUAL opt-out while staying off); audit effective changes.
    if before != (record.auto_scheduling_enabled,
                  record.auto_scheduling_opted_out,
                  record.auto_scheduling_requested_at):
        record.auto_scheduling_changed_at = timezone.now()
        record.auto_scheduling_source = source
        record.save(update_fields=["auto_scheduling_enabled",
                                   "auto_scheduling_opted_out",
                                   "auto_scheduling_requested_at",
                                   "auto_scheduling_changed_at",
                                   "auto_scheduling_source",
                                   "updated_at"])
    if was_enabled != is_enabled:
        WhatsAppOptInEvent.objects.create(
            opt_in=record, kind=WhatsAppOptInEvent.Kind.SCHEDULING,
            from_status="auto" if was_enabled else "manual_only",
            to_status="auto" if is_enabled else "manual_only",
            basis=basis or source, source=source,
            recorded_by=recorded_by)
    return record


def request_auto_scheduling(program, family, recorded_by=None):
    """Record a family's request to turn auto-scheduling on when
    no organizer-set main shelter exists yet. Idempotent: a
    repeat request keeps the original timestamp and writes no
    second audit event. Does not enable auto-scheduling."""
    record = get_opt_in(program, family)
    if record is None:
        record, _ = ensure_opt_in(
            program, family, status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Family asked to turn on auto-scheduling in the app",
            source="family_self", recorded_by=recorded_by)
    if record.auto_scheduling_requested_at is None:
        record.auto_scheduling_requested_at = timezone.now()
        record.auto_scheduling_source = "family_self"
        record.save(update_fields=["auto_scheduling_requested_at",
                                   "auto_scheduling_source",
                                   "updated_at"])
        WhatsAppOptInEvent.objects.create(
            opt_in=record, kind=WhatsAppOptInEvent.Kind.SCHEDULING,
            from_status="manual_only",
            to_status="requested_main_shelter",
            basis="Family asked an organizer to set a main shelter "
                  "so auto-scheduling can be turned on",
            source="family_self", recorded_by=recorded_by)
    return record


def is_auto_scheduling_enabled(program, family):
    """True only when an organizer or the family explicitly
    enabled it (and it has not been turned off since).
    Default: False for everyone."""
    record = get_opt_in(program, family)
    return bool(record and record.auto_scheduling_enabled
                and not record.auto_scheduling_opted_out)


def is_manual_only(program, family):
    """Effective off state: not explicitly enabled, or opted out.
    No record at all is off, never auto."""
    return not is_auto_scheduling_enabled(program, family)


def _is_minor_for_messaging(member):
    if member.is_minor:
        return True
    return member.relationship == "child" and not (
        member.date_of_birth and member.date_of_birth_verified)


def adult_contact(family):
    """(adult_member_or_None, minor_only_member_or_None): minors are
    routed around to the family primary / adult parent contact."""
    members = [m for m in family.members.all() if m.phone]
    adults = [m for m in members if not _is_minor_for_messaging(m)]
    if not adults:
        return None, (members[0] if members else None)
    adults.sort(key=lambda m: (not m.is_primary,
                               m.relationship not in ("self", "spouse",
                                                      "parent"),
                               m.created_at))
    return adults[0], None


def welcome_body(program):
    program_name = program.brand_name if program else "Annalakshmi"
    return (
        f"Namaste! You have been added to {program_name}'s approved "
        f"volunteers list. You will receive WhatsApp messages to sign "
        f"up for volunteering shifts. Reply YES to stay in the "
        f"program, MANUAL to opt out of auto-scheduling "
        f"(no offer messages; you can still manually pick shifts "
        f"occasionally via link/app, and will still get confirmations "
        f"and reminders for shifts you choose), or LEAVE to opt out "
        f"of the program entirely. Reply STOP to stop all messages.")


def send_welcome(program, family):
    """Welcome message when a volunteer is added to a program list.

    The welcome is the opt-in notice: unknown families may receive
    it, opted-out/STOP-suppressed never (the blocked attempt is
    logged). No opt-out after it means opted in. Routed to the adult
    contact, and tracked as the introduction (intro_sent_at) so the
    first shift message does not repeat it. Returns the log or None
    when a welcome was already sent.
    """
    from django.conf import settings

    from .models import NotificationLog
    from .providers import button_payload, first_name, send_whatsapp

    record = get_opt_in(program, family)
    if record is not None and record.intro_sent_at is not None:
        return None
    member, minor_only = adult_contact(family)
    if member is None:
        if minor_only is None:
            return None
        return NotificationLog.objects.create(
            program=program, phone=minor_only.phone,
            template=settings.WHATSAPP_INTRO_TEMPLATE,
            body=welcome_body(program),
            payload={"blocked_reason": "minor_no_adult_contact",
                     "family_id": str(family.id)},
            status=NotificationLog.Status.BLOCKED,
            error="minor_no_adult_contact",
            reference_type="program_welcome",
            reference_id=str(record.id) if record else "")
    allowed, reason, record = can_send_business_message(
        program, family, phone=member.phone, welcome=True)
    if not allowed:
        return NotificationLog.objects.create(
            program=program, phone=member.phone,
            template=settings.WHATSAPP_INTRO_TEMPLATE,
            body=welcome_body(program),
            payload={"blocked_reason": reason,
                     "family_id": str(family.id)},
            status=NotificationLog.Status.BLOCKED, error=reason,
            reference_type="program_welcome",
            reference_id=str(record.id) if record else "")
    log = send_whatsapp(
        member.phone, settings.WHATSAPP_INTRO_TEMPLATE,
        body=welcome_body(program), user=member.user,
        payload={"template_params": [first_name(member.name)],
                 "button_payloads": [
                     button_payload("intro", a, family.id)
                     for a in ("yes", "manual", "leave")]},
        reference_type="program_welcome",
        reference_id=record.id if record else "", program=program,
        template_kind="intro")
    if record is not None and log.status in ("sent", "dev"):
        record.intro_sent_at = timezone.now()
        record.save(update_fields=["intro_sent_at", "updated_at"])
    return log


def handle_inbound_keyword(phone, text, program=None):
    """Honour an inbound keyword immediately.

    This is the service the WhatsApp inbound webhook calls (see
    communications/views.py); it is also directly testable without
    Meta. Keywords (welcome message + WhatsApp policy):

    - YES: stay — confirmed opt-in. Auto-scheduling stays off
      unless an organizer enabled it; YES only clears a MANUAL
      opt-out. Never overrides a STOP opt-out (that needs START).
    - MANUAL: auto-scheduling opt-out only. Stays in the program,
      can manually pick shifts, confirmations/reminders kept.
    - LEAVE: program opt-out — membership removed/inactive, no
      program messages. Supervisor re-add with attestation, START,
      or the user joining again reactivates.
    - STOP: program opt-out plus phone-level suppression (no
      business messages at all); only START / claim+consent clears.
    - START: rejoin/reactivate — confirmed, membership active,
      MANUAL opt-out cleared (auto-scheduling still only on if an
      organizer enabled it), welcome sent again.

    Offer Yes/No replies remain a separate webhook concern (a bare
    YES here means "stay", per the welcome message). Returns
    {action, phone, programs, matched_families}.
    """
    phone = normalize_phone(phone or "")
    keyword = " ".join((text or "").strip().upper().split()).strip(".!")
    if keyword in STOP_KEYWORDS:
        action = "program_opted_out"
    elif keyword in LEAVE_KEYWORDS:
        action = "program_opted_out"
    elif keyword in START_KEYWORDS:
        action = "reactivated"
    elif keyword in MANUAL_KEYWORDS:
        action = "manual_only"
    elif keyword in YES_KEYWORDS:
        action = "staying"
    else:
        return {"action": "ignored", "phone": phone, "programs": [],
                "matched_families": 0}
    is_stop = keyword in STOP_KEYWORDS

    from apps.families.models import FamilyMember
    from apps.programs.models import ProgramMembership

    members = list(FamilyMember.objects.filter(phone=phone)
                   .select_related("family"))
    families = {m.family_id: m.family for m in members}
    memberships = ProgramMembership.objects.filter(
        family_id__in=families).select_related("program")
    if program is not None:
        memberships = memberships.filter(program=program)
    pairs = {(m.program_id, m.family_id): (m.program, m.family)
             for m in memberships}
    if program is not None:
        for family in families.values():
            pairs.setdefault((program.id, family.id), (program, family))

    slugs = []
    if action == "program_opted_out":
        if is_stop:
            WhatsAppPhoneSuppression.objects.get_or_create(
                phone=phone, program=program,
                defaults={"reason": "inbound_stop"})
        for prog, family in pairs.values():
            record, _ = ensure_opt_in(
                prog, family, status=WhatsAppOptIn.Status.OPTED_OUT,
                basis=("Volunteer replied STOP on WhatsApp" if is_stop
                       else "Volunteer replied LEAVE on WhatsApp"),
                source="inbound_stop" if is_stop else "inbound_leave",
                recorded_by=None, volunteer_action=True)
            if record is not None and record.intro_sent_at is not None:
                # Rejoining later earns a fresh welcome.
                record.intro_sent_at = None
                record.save(update_fields=["intro_sent_at", "updated_at"])
            _set_membership_active(prog, family, False, None,
                                   "inbound_stop" if is_stop
                                   else "inbound_leave")
            slugs.append(prog.slug)
    elif action == "reactivated":
        suppressions = WhatsAppPhoneSuppression.objects.filter(phone=phone)
        if program is not None:
            suppressions = suppressions.filter(
                Q(program=program) | Q(program__isnull=True))
        suppressions.delete()
        for prog, family in pairs.values():
            ensure_opt_in(prog, family,
                          status=WhatsAppOptIn.Status.CONFIRMED,
                          basis="Volunteer replied START on WhatsApp",
                          source="inbound_start", recorded_by=None,
                          volunteer_action=True)
            set_auto_scheduling_opt_out(prog, family, False,
                                        "inbound_start")
            _set_membership_active(prog, family, True, None,
                                   "inbound_start")
            send_welcome(prog, family)
            slugs.append(prog.slug)
    elif action in ("manual_only", "staying"):
        # Neither overrides a STOP/program opt-out.
        if is_suppressed(phone, program):
            return {"action": "ignored_opted_out", "phone": phone,
                    "programs": [], "matched_families": len(families)}
        for prog, family in pairs.values():
            record = get_opt_in(prog, family)
            if record is not None and \
                    record.status == WhatsAppOptIn.Status.OPTED_OUT:
                continue
            ensure_opt_in(
                prog, family, status=WhatsAppOptIn.Status.CONFIRMED,
                basis=f"Volunteer replied {keyword} on WhatsApp",
                source="inbound_manual" if action == "manual_only"
                else "inbound_yes",
                recorded_by=None, volunteer_action=True)
            set_auto_scheduling_opt_out(
                prog, family, action == "manual_only",
                "inbound_manual" if action == "manual_only"
                else "inbound_yes")
            slugs.append(prog.slug)
        if not slugs and pairs:
            return {"action": "ignored_opted_out", "phone": phone,
                    "programs": [], "matched_families": len(families)}
    # Trial-batch metrics: replies/opt-outs update the batch the
    # welcome came from (warning threshold evaluated there).
    from .batches import record_reply

    for prog, _family in pairs.values():
        record_reply(phone, keyword, program=prog)
    return {"action": action, "phone": phone,
            "programs": sorted(set(slugs)),
            "matched_families": len(families)}
