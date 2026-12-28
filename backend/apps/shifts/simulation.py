"""Staging-only WhatsApp simulation links.

While Meta templates are in review and the WhatsApp provider is the
console, organizers still need to walk every volunteer journey end to
end. A simulation link stands in for one WhatsApp message + reply:
the public page at /simulate/<token>/ is clearly labelled a staging
simulation, shows the message the volunteer would receive, and its
buttons perform the same domain action the WhatsApp reply would
(accept/decline an offer, confirm/substitute on a reminder, cover a
replacement, YES/MANUAL/LEAVE/STOP/START via
communications.optin.handle_inbound_keyword, confirm a family invite,
decide party join requests, upload pictures, request/verify an OTP).

Security shape mirrors party action links: 256-bit token in the URL,
only its SHA-256 hash stored (VolunteerActionToken with ``kind`` set
and no party actions), short expiry, revocable, rate limited per
token+IP, and invalid/expired/revoked/wrong-scope all collapse to the
same generic 404. Creation and use are both refused unless
APP_ENVIRONMENT is staging or local, so a link minted on staging is
dead in production even if the row somehow exists there. The OTP
code is shown on the page only under that same staging/local gate
and is never stored on the link.
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.communications.optin import adult_contact, handle_inbound_keyword, welcome_body
from apps.communications.providers import force_console_whatsapp
from apps.programs.permissions import can_coordinate_program, can_coordinate_shelter

from . import services
from .action_links import hash_token
from .models import (
    CookingParty,
    JoinRequest,
    Photo,
    ReplacementRequest,
    Shift,
    ShiftOffer,
    VolunteerActionToken,
)

Kind = VolunteerActionToken.SimulationKind
SIMULATION_ENVIRONMENTS = ("staging", "local")
DEFAULT_EXPIRES_HOURS = 72
MAX_EXPIRES_HOURS = 24 * 14

# Reply buttons each kind may perform. Anything else is refused, so a
# link for one journey can never drive another journey's action.
ALLOWED_ACTIONS = {
    Kind.OFFER: {"accept", "decline", "choose_alternate"},
    Kind.REMINDER: {"confirm", "substitute"},
    Kind.REPLACEMENT: {"cover", "decline"},
    Kind.WELCOME: {"YES", "MANUAL", "LEAVE", "STOP", "START"},
    Kind.FAMILY_INVITE: {"confirm"},
    Kind.PARTY_DECISION: {"accept_join", "decline_join"},
    Kind.UPLOAD_PICS: {"upload"},
    Kind.OTP: {"request_code", "verify_code"},
}


class SimulationError(Exception):
    """Organizer-facing creation error (message is safe to show)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


class SimulationActionError(Exception):
    """Public-page action error; status 404 means generic not-found."""

    def __init__(self, message, status=409):
        super().__init__(message)
        self.message, self.status = message, status


def simulation_enabled():
    return getattr(settings, "APP_ENVIRONMENT", "") in SIMULATION_ENVIRONMENTS


def environment_label():
    env = getattr(settings, "APP_ENVIRONMENT", "") or "local"
    return "Staging" if env == "staging" else "Local"


def create_simulation_link(scope, created_by=None, expires_in_hours=None):
    """Mint a link for a resolved scope; returns (token, raw, url).

    The raw token exists only in the returned URL, shown once to the
    organizer to copy/share. Only its hash is stored.
    """
    if not simulation_enabled():
        raise SimulationError("Not found.", status=404)
    try:
        hours = int(expires_in_hours or DEFAULT_EXPIRES_HOURS)
    except (TypeError, ValueError):
        raise SimulationError(
            "expires_in_hours must be a whole number of hours.") from None
    if not 1 <= hours <= MAX_EXPIRES_HOURS:
        raise SimulationError(
            f"expires_in_hours must be between 1 and {MAX_EXPIRES_HOURS}.")
    raw = secrets.token_urlsafe(32)
    token = VolunteerActionToken.objects.create(
        kind=scope["kind"], family=scope["family"],
        program=scope.get("program"), party=scope.get("party"),
        shift=scope.get("shift"), offer=scope.get("offer"),
        replacement=scope.get("replacement"), member=scope.get("member"),
        join_request=scope.get("join_request"),
        token_hash=hash_token(raw), actions=[],
        expires_at=timezone.now() + timedelta(hours=hours),
        created_by=created_by)
    url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/simulate/{raw}/"
    return token, raw, url


def resolve_simulation_token(raw_token):
    """Valid simulation token or None (caller returns generic 404).

    Production is folded into None on purpose: a simulation link must
    be indistinguishable from a made-up one there.
    """
    if not simulation_enabled():
        return None
    if not raw_token or len(raw_token) > 200:
        return None
    token = VolunteerActionToken.objects.select_related(
        "family", "program", "member", "member__family",
        "party", "party__host_family", "party__program",
        "party__shift__shelter__program", "shift__shelter__program",
        "offer", "offer__family", "offer__shift__shelter__program",
        "replacement", "replacement__shift__shelter__program",
        "replacement__requested_by_family",
        "replacement__claimed_by_family",
        "join_request", "join_request__family", "join_request__party",
    ).exclude(kind="").filter(token_hash=hash_token(raw_token)).first()
    if token is None or not token.is_valid:
        return None
    return token


def record_result(token, action, result):
    token.last_action = action
    token.last_result = result
    token.last_action_at = timezone.now()
    token.last_used_at = token.last_action_at
    token.use_count += 1
    token.save(update_fields=[
        "last_action", "last_result", "last_action_at", "last_used_at",
        "use_count", "updated_at"])


def phone_for(token):
    """Adult contact phone the simulated message addresses, or ''."""
    if token.member_id and token.member.phone:
        return token.member.phone
    member, _minor_only = adult_contact(token.family)
    return member.phone if member else ""


def masked_phone(phone):
    return f"•••{phone[-4:]}" if phone and len(phone) >= 4 else ""


# --- Organizer scope resolution -------------------------------------
# One place decides what a link is about and whether the organizer may
# mint it, so the API and the mobile picker share the same rules.

def _fetch(model, value, label):
    if not value:
        return None
    try:
        qs = model.objects if hasattr(model, "objects") else model
        obj = qs.filter(pk=value).first()
    except (ValidationError, ValueError, TypeError):
        raise SimulationError(f"{label} is not a valid id.") from None
    if obj is None:
        raise SimulationError(f"{label} not found.", status=404)
    return obj


def _id(data, *names):
    for name in names:
        value = data.get(name)
        if value not in (None, ""):
            return value
    return None


def _check_match(supplied, derived, label):
    if supplied is not None and derived is not None \
            and supplied.pk != derived.pk:
        raise SimulationError(f"{label} does not match the other ids given.")


def _program_for_family(family):
    memberships = list(family.program_memberships.filter(
        status="active").select_related("program")[:2])
    if len(memberships) == 1:
        return memberships[0].program
    return None


def resolve_scope(data, user):
    """Validate {kind, *_id...} + organizer scope -> scope dict.

    Coordinator scope is shelter-tight when the journey names a
    shelter (offer/reminder/replacement/shift/party-with-shift):
    a coordinator of another shelter in the same program may not
    mint it. Program-level journeys (welcome, family invite, OTP,
    shelter-less party) need coordinator-or-supervisor of the
    program. Supervisors/admins pass either way via the helpers.
    """
    from apps.families.models import Family, FamilyMember
    from apps.programs.models import Program, ProgramMembership

    if not simulation_enabled():
        raise SimulationError("Not found.", status=404)
    kind = str(data.get("kind") or "").strip()
    if kind not in Kind.values:
        raise SimulationError(
            f"kind must be one of {', '.join(Kind.values)}.")

    family = _fetch(Family, _id(data, "family_id", "family"), "family_id")
    member = _fetch(FamilyMember, _id(data, "member_id", "member"),
                    "member_id")
    shift = _fetch(Shift.objects.select_related("shelter__program"),
                   _id(data, "shift_id", "shift"), "shift_id")
    offer = _fetch(
        ShiftOffer.objects.select_related(
            "family", "shift__shelter__program"),
        _id(data, "offer_id", "offer"), "offer_id")
    replacement = _fetch(
        ReplacementRequest.objects.select_related(
            "shift__shelter__program", "requested_by_family", "offer"),
        _id(data, "replacement_id", "replacement"), "replacement_id")
    party = _fetch(
        CookingParty.objects.select_related(
            "host_family", "program", "shift__shelter__program"),
        _id(data, "party_id", "party"), "party_id")
    join = _fetch(
        JoinRequest.objects.select_related("family", "party"),
        _id(data, "join_request_id", "join_request"), "join_request_id")
    program = None
    if _id(data, "program_id", "program"):
        program = _fetch(Program, _id(data, "program_id", "program"),
                         "program_id")
    elif data.get("program_slug"):
        program = Program.objects.filter(
            slug=data["program_slug"], is_active=True).first()
        if program is None:
            raise SimulationError("program_slug not found.", status=404)

    if member is not None:
        _check_match(family, member.family, "family_id")
        family = member.family
    if offer is not None:
        _check_match(family, offer.family, "family_id")
        _check_match(shift, offer.shift, "shift_id")
        family, shift = offer.family, offer.shift
    if replacement is not None:
        _check_match(shift, replacement.shift, "shift_id")
        shift = replacement.shift
    if party is not None:
        if shift is not None and party.shift_id \
                and party.shift_id != shift.pk:
            raise SimulationError("party_id does not match shift_id.")
        shift = shift or party.shift
    if join is not None:
        _check_match(party, join.party, "party_id")
        party = join.party
        shift = shift or party.shift

    # Kind requirements + deriving the actor family.
    if kind in (Kind.OFFER, Kind.REMINDER):
        if offer is None:
            if shift is None or family is None:
                raise SimulationError(
                    f"{kind} needs offer_id, or shift_id + family_id.")
            wanted = (ShiftOffer.Status.OFFERED if kind == Kind.OFFER
                      else ShiftOffer.Status.ACCEPTED)
            offer = ShiftOffer.objects.filter(
                shift=shift, family=family, status=wanted).first()
            if offer is None:
                raise SimulationError(
                    f"No {wanted} offer for that family on that Signup.",
                    status=404)
    elif kind == Kind.REPLACEMENT:
        if replacement is None:
            raise SimulationError("replacement needs replacement_id.")
        if family is None:
            raise SimulationError(
                "replacement needs family_id (the family being asked "
                "to cover).")
        if family.pk == replacement.requested_by_family_id:
            raise SimulationError(
                "That family is the one asking for a replacement.")
    elif kind == Kind.WELCOME:
        if family is None:
            raise SimulationError("welcome needs family_id or member_id.")
    elif kind == Kind.FAMILY_INVITE:
        if member is None:
            raise SimulationError("family_invite needs member_id.")
    elif kind == Kind.PARTY_DECISION:
        if party is None:
            raise SimulationError("party_decision needs party_id.")
        if family is None:
            family = party.host_family
        if join is not None and family.pk not in (
                party.host_family_id, join.family_id):
            raise SimulationError(
                "family_id is neither the party host nor the join "
                "requester.")
        if join is None and family.pk != party.host_family_id:
            join = party.join_requests.filter(family=family).order_by(
                "-created_at").first()
    elif kind == Kind.UPLOAD_PICS:
        if party is None and shift is None:
            raise SimulationError("upload_pics needs party_id or shift_id.")
        if family is None and party is not None:
            family = party.host_family
        if family is None and shift is not None:
            family = services.slot_family(shift, "cook")
        if family is None:
            raise SimulationError(
                "upload_pics needs family_id (no host family to "
                "derive it from).")
    elif kind == Kind.OTP:
        if family is None:
            raise SimulationError("otp needs family_id or member_id.")

    # Program: explicit wins only when it agrees with the objects.
    derived_program = None
    if shift is not None:
        derived_program = shift.shelter.program
    elif party is not None:
        derived_program = party.program
    if program is not None and derived_program is not None \
            and program.pk != derived_program.pk:
        raise SimulationError("program does not match the other ids given.")
    program = program or derived_program
    if program is None and family is not None:
        program = _program_for_family(family)
    if program is None:
        raise SimulationError(
            "program_slug is required (could not derive one program "
            "from the ids given).")

    # A phone-addressed journey needs an adult contact: minors are
    # never messaged directly, simulation included.
    if kind in (Kind.WELCOME, Kind.FAMILY_INVITE, Kind.OTP):
        if member is not None:
            if member.is_minor:
                raise SimulationError(
                    "That member is a minor; preview links go to "
                    "an adult contact.")
            if not member.phone:
                raise SimulationError("That member has no phone number.")
        else:
            adult, _minor = adult_contact(family)
            if adult is None:
                raise SimulationError(
                    "That family has no adult contact with a phone "
                    "number.")
            member = adult
    if kind == Kind.REPLACEMENT and not ProgramMembership.objects.filter(
            program=program, family=family, status="active").exists():
        raise SimulationError(
            "The covering family is not an active volunteer in this "
            "program.")

    shelter = shift.shelter if shift is not None else None
    allowed = (can_coordinate_shelter(user, shelter) if shelter is not None
               else can_coordinate_program(user, program))
    if not allowed:
        raise SimulationError(
            "Organizer access for that shelter/program is required.",
            status=403)
    return {"kind": kind, "family": family, "program": program,
            "party": party, "shift": shift, "offer": offer,
            "replacement": replacement, "member": member,
            "join_request": join}


def link_scope_allowed(user, token):
    """May this organizer list/revoke this link? Same scope as minting."""
    shelter = token.shift.shelter if token.shift_id else None
    if shelter is not None:
        return can_coordinate_shelter(user, shelter)
    return bool(token.program_id
                and can_coordinate_program(user, token.program))


def link_payload(token, url=None):
    data = {
        "id": str(token.id), "kind": token.kind,
        "kind_label": Kind(token.kind).label if token.kind else "",
        "simulation": True,
        "environment": getattr(settings, "APP_ENVIRONMENT", "") or "local",
        "family_id": str(token.family_id),
        "family_name": token.family.name,
        "program_id": str(token.program_id) if token.program_id else None,
        "program_slug": token.program.slug if token.program_id else None,
        "shift_id": str(token.shift_id) if token.shift_id else None,
        "offer_id": str(token.offer_id) if token.offer_id else None,
        "replacement_id": (str(token.replacement_id)
                           if token.replacement_id else None),
        "party_id": str(token.party_id) if token.party_id else None,
        "member_id": str(token.member_id) if token.member_id else None,
        "join_request_id": (str(token.join_request_id)
                            if token.join_request_id else None),
        "expires_at": token.expires_at, "revoked_at": token.revoked_at,
        "use_count": token.use_count, "last_used_at": token.last_used_at,
        "last_action": token.last_action, "last_result": token.last_result,
        "last_action_at": token.last_action_at,
        "created_at": token.created_at,
    }
    if url is not None:
        data["url"] = url  # returned once, at mint time only
    return data


# --- Public page state ----------------------------------------------

def _shift_line(shift):
    return (f"{shift.shelter.name} on Sunday {shift.date:%b %d, %Y}"
            if shift else "")


def _alternates(token):
    if token.kind != Kind.OFFER or not token.offer_id:
        return []
    offer = ShiftOffer.objects.select_related(
        "shift__shelter").get(pk=token.offer_id)
    if offer.status != ShiftOffer.Status.DECLINED:
        return []
    return services.alternate_shifts(offer)


def simulation_context(token):
    """Everything the public page renders for this link."""
    kind = token.kind
    program = token.program
    brand = program.brand_name if program else "Annalakshmi"
    family = token.family
    shift = token.shift
    party = token.party
    offer = token.offer
    replacement = token.replacement
    member = token.member
    ctx = {
        "token": token, "kind": kind,
        "kind_label": Kind(kind).label,
        "brand": brand,
        "tagline": program.tagline if program else "Together We Serve Better",
        "environment_label": environment_label(),
        "family": family, "shift": shift, "party": party,
        "offer": offer, "replacement": replacement, "member": member,
        "phone_masked": masked_phone(phone_for(token)),
        "title": Kind(kind).label, "message": "", "details": [],
        "actions": [], "alternates": [], "join_requests": [],
        "own_join": None, "state": "", "upload": False, "otp": False,
    }
    if family:
        ctx["details"].append(("Family", family.name))
    if shift:
        ctx["details"].append(("Signup", _shift_line(shift)))
        ctx["details"].append(("Meals needed", str(shift.meals_needed)))

    if kind == Kind.OFFER and offer:
        ctx["title"] = "Would your family like to serve?"
        ctx["message"] = (
            f"Namaste {family.name}! Would your family like to cook + "
            f"deliver for {_shift_line(shift)}? Reply YES to accept "
            f"or NO and we will suggest 3 other Signups.")
        ctx["details"].append(("Offer status", offer.get_status_display()))
        if offer.status == ShiftOffer.Status.OFFERED:
            ctx["actions"] = [
                {"value": "accept", "label": "Accept (YES)"},
                {"value": "decline", "label": "Decline (NO)",
                 "secondary": True},
            ]
        elif offer.status == ShiftOffer.Status.DECLINED:
            ctx["state"] = ("You declined that Signup. Pick another "
                            "Signup below, or close this page.")
            ctx["alternates"] = _alternates(token)
        elif offer.status == ShiftOffer.Status.ACCEPTED:
            ctx["state"] = "Your family is confirmed for this Signup."
        else:
            ctx["state"] = f"This offer is {offer.get_status_display().lower()}."
    elif kind == Kind.REMINDER and offer:
        ctx["title"] = "Reminder: your Signup is coming up"
        ctx["message"] = (
            f"Reminder: your family cooks for {_shift_line(shift)}. "
            f"Please confirm you are still coming, or ask for a "
            f"substitute and we will help.")
        ctx["details"].append(("Offer status", offer.get_status_display()))
        live = ReplacementRequest.objects.filter(
            shift=shift, requested_by_family=family,
            status__in=[ReplacementRequest.Status.OPEN,
                        ReplacementRequest.Status.CLAIMED]).first()
        if live:
            ctx["state"] = (
                "A substitute has been requested; your family stays "
                "assigned until another family claims and the swap "
                "is confirmed.")
        elif offer.status == ShiftOffer.Status.ACCEPTED:
            ctx["actions"] = [
                {"value": "confirm", "label": "Confirm we are coming"},
                {"value": "substitute", "label": "Need a substitute",
                 "secondary": True},
            ]
        else:
            ctx["state"] = (
                f"This assignment is {offer.get_status_display().lower()}.")
    elif kind == Kind.REPLACEMENT and replacement:
        ctx["title"] = "Can your family cover a Signup?"
        ctx["message"] = (
            f"Namaste {family.name}! {replacement.requested_by_family.name} "
            f"needs a substitute for {_shift_line(shift)}. Can your "
            f"family cover it?")
        ctx["details"].append(
            ("Replacement status", replacement.get_status_display()))
        if replacement.status == ReplacementRequest.Status.OPEN:
            ctx["actions"] = [
                {"value": "cover", "label": "We can cover"},
                {"value": "decline", "label": "Cannot cover",
                 "secondary": True},
            ]
        elif replacement.status == ReplacementRequest.Status.CLAIMED \
                and replacement.claimed_by_family_id == family.pk:
            ctx["state"] = (
                "Your family offered to cover. The swap completes "
                "once it is confirmed.")
            ctx["actions"] = [
                {"value": "decline", "label": "Withdraw our offer",
                 "secondary": True}]
        else:
            ctx["state"] = (
                "This replacement is "
                f"{replacement.get_status_display().lower()}.")
    elif kind == Kind.WELCOME:
        ctx["title"] = "Welcome to the volunteers list"
        ctx["message"] = welcome_body(program)
        ctx["actions"] = [
            {"value": "YES", "label": "YES — stay on auto-scheduling"},
            {"value": "MANUAL", "label": "MANUAL — I will pick shifts",
             "secondary": True},
            {"value": "LEAVE", "label": "LEAVE — opt out of program",
             "secondary": True},
            {"value": "STOP", "label": "STOP — stop all messages",
             "secondary": True},
            {"value": "START", "label": "START — rejoin / restart",
             "secondary": True},
        ]
    elif kind == Kind.FAMILY_INVITE and member:
        ctx["title"] = "You were added to a family"
        ctx["message"] = (
            f"Namaste {member.name}! {family.name} added you on the "
            f"{brand} app. Confirm this is your number to finish "
            f"joining the family.")
        ctx["details"].append(("Member", member.name))
        if member.phone_verified:
            ctx["state"] = "This number is already confirmed."
        else:
            ctx["actions"] = [
                {"value": "confirm", "label": "Confirm my number"}]
    elif kind == Kind.PARTY_DECISION and party:
        ctx["title"] = "Cooking party"
        ctx["details"] += [
            ("Party", party.title),
            ("Date", f"{party.date:%b %d, %Y}"),
            ("Host family", party.host_family.name),
            ("Party status", party.get_status_display()),
        ]
        if family.pk == party.host_family_id:
            ctx["message"] = (
                f"Namaste {family.name}! Here are the join requests "
                f"for your cooking party on {party.date:%b %d}. "
                f"Accepting shares your address with that family.")
            for join in party.join_requests.select_related(
                    "family").order_by("created_at"):
                primary = join.family.members.filter(
                    is_primary=True).first()
                first = (primary.name.split()[0]
                         if primary and primary.name
                         else join.family.name.split()[0])
                ctx["join_requests"].append({
                    "id": str(join.id), "first_name": first,
                    "guest_count": join.guest_count,
                    "status": join.status,
                    "status_label": join.get_status_display()})
            if not ctx["join_requests"]:
                ctx["state"] = "No join requests yet."
        else:
            join = token.join_request or party.join_requests.filter(
                family=family).order_by("-created_at").first()
            ctx["own_join"] = join
            if join:
                ctx["message"] = (
                    f"Namaste {family.name}! Your request to join "
                    f"{party.host_family.name}'s cooking party on "
                    f"{party.date:%b %d} is "
                    f"{join.get_status_display().lower()}.")
                ctx["state"] = (
                    f"Join request: {join.get_status_display()}.")
            else:
                ctx["message"] = (
                    f"Namaste {family.name}! {party.host_family.name} "
                    f"hosts a cooking party on {party.date:%b %d}.")
                ctx["state"] = "No join request from your family yet."
    elif kind == Kind.UPLOAD_PICS:
        ctx["title"] = "Upload pictures"
        where = (f"the cooking party on {party.date:%b %d}" if party
                 else _shift_line(shift))
        ctx["message"] = (
            f"Namaste {family.name}! Please upload pictures from "
            f"{where} so we can share a thank-you post.")
        ctx["upload"] = True
    elif kind == Kind.OTP:
        ctx["title"] = "Sign-in code"
        ctx["message"] = (
            f"Your {brand} sign-in code is sent on WhatsApp to "
            f"{ctx['phone_masked'] or 'your number'}. In this preview "
            f"the code is shown here instead.")
        ctx["otp"] = True
        ctx["actions"] = [
            {"value": "request_code", "label": "Show my code"}]
    return ctx


# --- Public actions ---------------------------------------------------

def _fresh_offer(token):
    offer = ShiftOffer.objects.select_related(
        "family", "shift__shelter__program").get(pk=token.offer_id)
    if offer.family_id != token.family_id:
        raise SimulationActionError("This link is not valid.", status=404)
    return offer


def perform_action(token, action, data, files=None):
    """Run one simulated reply. Returns {result, otp_code?}.

    Raises SimulationActionError for state conflicts (409), bad
    input (400), or scope drift (404 generic). Downstream sends
    (confirmation, welcome, OTP) are forced to the console provider:
    a simulation must never message a real volunteer.
    """
    from .feed import feed_suppressed

    with force_console_whatsapp(), feed_suppressed():
        return _perform_action(token, action, data, files)


def _perform_action(token, action, data, files=None):
    files = files or {}
    if action not in ALLOWED_ACTIONS.get(token.kind, set()):
        raise SimulationActionError(
            "That reply is not available here.", status=400)
    kind, family = token.kind, token.family

    if kind == Kind.OFFER:
        offer = _fresh_offer(token)
        if action == "accept":
            if offer.shift.date < timezone.localdate():
                raise SimulationActionError(
                    "That Signup has passed, so it can no longer be "
                    "confirmed.")
            if offer.status != ShiftOffer.Status.OFFERED:
                raise SimulationActionError("This offer is no longer open.")
            try:
                services.accept_offer(offer)
            except ValueError as exc:
                raise SimulationActionError(str(exc), status=403) from None
            return {"result": f"Accepted. {family.name} is confirmed "
                              f"for {_shift_line(offer.shift)}."}
        if action == "decline":
            if offer.status != ShiftOffer.Status.OFFERED:
                raise SimulationActionError("This offer is no longer open.")
            alternates = services.decline_offer(
                offer, str(data.get("reason") or "")[:255])
            return {"result": "Declined. "
                              + ("Here are other Signups to pick from."
                                 if alternates else
                                 "No other open Signups right now.")}
        # choose_alternate
        if offer.status != ShiftOffer.Status.DECLINED:
            raise SimulationActionError(
                "Decline the offered Signup first, then pick an alternate.")
        alternate_ids = {str(s.pk) for s in services.alternate_shifts(offer)}
        shift_id = str(data.get("shift_id") or "")
        if shift_id not in alternate_ids:
            raise SimulationActionError(
                "That Signup is not one of the alternates offered.",
                status=400)
        shift = Shift.objects.get(pk=shift_id)
        new_offer = ShiftOffer.objects.filter(
            shift=shift, family=family, role=offer.role).order_by(
            "-created_at").first() or ShiftOffer(
            shift=shift, family=family, role=offer.role)
        new_offer.status = ShiftOffer.Status.OFFERED
        new_offer.save()
        try:
            services.accept_offer(new_offer)
        except ValueError as exc:
            raise SimulationActionError(str(exc), status=403) from None
        return {"result": f"Alternate chosen. {family.name} is "
                          f"confirmed for {_shift_line(shift)}."}

    if kind == Kind.REMINDER:
        offer = _fresh_offer(token)
        if offer.status != ShiftOffer.Status.ACCEPTED:
            raise SimulationActionError(
                "This assignment is no longer confirmed.")
        if action == "confirm":
            return {"result": f"Confirmed. {family.name} is coming "
                              f"for {_shift_line(offer.shift)}."}
        req = services.request_replacement(
            offer, note=str(data.get("note") or "")[:500])
        return {"result": "Substitute requested. Your family stays "
                          "assigned until another family claims and "
                          f"the swap is confirmed. (Replacement "
                          f"{req.status}.)"}

    if kind == Kind.REPLACEMENT:
        req = ReplacementRequest.objects.select_related(
            "shift__shelter__program", "requested_by_family",
            "claimed_by_family").get(pk=token.replacement_id)
        if action == "cover":
            if req.claimed_by_family_id == family.pk \
                    and req.status == ReplacementRequest.Status.CLAIMED:
                return {"result": "Your family already offered to cover; "
                                  "awaiting confirmation."}
            if req.status != ReplacementRequest.Status.OPEN:
                raise SimulationActionError(
                    "This replacement was already claimed or closed.")
            req.claimed_by_family = family
            req.claimed_at = timezone.now()
            req.status = ReplacementRequest.Status.CLAIMED
            req.save(update_fields=["claimed_by_family", "claimed_at",
                                    "status", "updated_at"])
            services.notify_family(
                req.requested_by_family,
                f"{family.name} offered to take your "
                f"{req.shift.shelter.name} shift on "
                f"{req.shift.date:%b %d}. Please confirm in the app.",
                program=req.shift.shelter.program, reference_id=req.id)
            return {"result": f"Thank you. {family.name} offered to "
                              f"cover {_shift_line(req.shift)}; the "
                              f"swap completes once confirmed."}
        # decline
        if req.status == ReplacementRequest.Status.CLAIMED \
                and req.claimed_by_family_id == family.pk:
            req.claimed_by_family = None
            req.claimed_at = None
            req.status = ReplacementRequest.Status.OPEN
            req.save(update_fields=["claimed_by_family", "claimed_at",
                                    "status", "updated_at"])
            return {"result": "Your offer to cover was withdrawn; the "
                              "replacement is open again."}
        if req.status in (ReplacementRequest.Status.CONFIRMED,
                          ReplacementRequest.Status.CANCELLED):
            raise SimulationActionError("This replacement is already closed.")
        return {"result": "Declined. Thank you for letting us know; "
                          "another family will be asked."}

    if kind == Kind.WELCOME:
        phone = phone_for(token)
        if not phone:
            raise SimulationActionError(
                "No adult contact phone for this family.", status=400)
        outcome = handle_inbound_keyword(phone, action, program=token.program)
        labels = {
            "staying": "YES recorded: staying on the auto-scheduling list.",
            "manual_only": "MANUAL recorded: auto-scheduling off; "
                           "manual shift picking and reminders kept.",
            "program_opted_out": f"{action} recorded: opted out of "
                                 f"the program.",
            "reactivated": "START recorded: rejoined and reactivated.",
            "ignored_opted_out": f"{action} ignored: this number "
                                 f"opted out (STOP); reply START to "
                                 f"rejoin.",
            "ignored": f"{action} was not recognised.",
        }
        return {"result": labels.get(
            outcome["action"], f"{action} recorded ({outcome['action']}).")}

    if kind == Kind.FAMILY_INVITE:
        member = token.member
        if member is None or member.family_id != token.family_id:
            raise SimulationActionError("This link is not valid.", status=404)
        from apps.communications.optin import is_suppressed

        if is_suppressed(member.phone, token.program):
            raise SimulationActionError(
                "This number opted out of WhatsApp messages (STOP). "
                "Reply START before confirming.")
        if member.phone_verified:
            return {"result": f"{member.name}'s number is already confirmed."}
        member.phone_verified = True
        member.save(update_fields=["phone_verified", "updated_at"])
        return {"result": f"Confirmed. {member.name} is verified as "
                          f"part of {family.name}."}

    if kind == Kind.PARTY_DECISION:
        party = token.party
        if party is None or family.pk != party.host_family_id:
            raise SimulationActionError(
                "Only the host family can decide join requests.")
        join = JoinRequest.objects.filter(
            pk=data.get("join_id") or "", party=party).first() \
            if data.get("join_id") else None
        if join is None:
            raise SimulationActionError("This link is not valid.", status=404)
        try:
            services.respond_to_join_request(
                join, accept=action == "accept_join")
        except ValueError as exc:
            raise SimulationActionError(str(exc)) from None
        return {"result": f"Join request {join.status}."}

    if kind == Kind.UPLOAD_PICS:
        image = files.get("image")
        consent = str(data.get("consent_confirmed") or "") in (
            "true", "on", "1", "True")
        if image is None or not consent:
            raise SimulationActionError(
                "Choose a picture and confirm everyone pictured "
                "consented.", status=400)
        Photo.objects.create(
            uploaded_by=None, party=token.party,
            shift=(services.primary_of(token.shift)
                   if token.shift_id else
                   services.primary_of(token.party.shift)
                   if token.party_id and token.party.shift_id else None),
            image=image, caption=str(data.get("caption") or "")[:255],
            consent_confirmed=True)
        return {"result": "Picture uploaded. Thank you!"}

    if kind == Kind.OTP:
        from apps.accounts.services import (
            OTPError,
            request_otp,
            verify_otp_detailed,
        )

        phone = phone_for(token)
        if not phone:
            raise SimulationActionError(
                "No adult contact phone for this family.", status=400)
        try:
            if action == "request_code":
                _challenge, code = request_otp(phone, program=token.program)
                # Staging/local only: resolve_simulation_token already
                # refused production, so showing the code here can
                # never happen there. It is not stored on the link.
                return {"result": "Code shown below. It expires "
                                  "soon and works once.",
                        "otp_code": code}
            code = str(data.get("code") or "").strip()
            if not code:
                raise SimulationActionError(
                    "Enter the code first.", status=400)
            outcome = verify_otp_detailed(phone, code, program=token.program)
        except OTPError as exc:
            raise SimulationActionError(exc.message, status=exc.status) from None
        bits = ["Code verified; sign-in simulated."]
        if outcome["claimed_volunteer_record"]:
            bits.append("The volunteer record was claimed.")
        if outcome["claim_conflict"]:
            bits.append("A claim conflict was flagged for an organizer.")
        return {"result": " ".join(bits)}

    raise SimulationActionError(  # pragma: no cover - kinds are closed
        "That reply is not available here.", status=400)
