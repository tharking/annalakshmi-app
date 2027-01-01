"""Generic organizer invite links (invite engine Phase 4).

An organizer creates a shareable link for one Signup (neighbours,
friends, family) beyond named invites. The link carries a role
intent, expires in 7 days or at the end of the Signup date
(whichever first), and allows 10 redemptions by default (Kamal,
Dec 26 2026). Only the token hash is stored; the raw token is
returned once at create/rotate for the share sheet.

Redemption lands the family in the Signup team through the same
instant-confirmation path as manual signup
(``confirm_self_signup`` with source=link), so blocked checks,
host/delivery race safety and contributor capacity are the
existing, tested ones. A family that is not yet a program member
joins the program on redemption: holding an organizer's link is
the authorization. Every signed-in attempt writes a redemption
audit row for the organizer list.

Privacy: the public landing payload is built field by field --
date, shelter names + meals, total meals, open roles, host
family name. Never a home/shelter address, phone, contact, or
payment handle.

The one-tap shared link (Kamal, Dec 28 2026) reuses one link per
primary Signup: any role, 365-day expiry, unlimited uses, auto
label, no form. Its token is derived deterministically (HMAC
with SECRET_KEY over the link id + purpose) so a later tap can
recompute the same URL while only the token hash is stored.
Revoking it (or letting it expire) makes the next tap mint a
fresh link with a fresh token.
"""
import base64
import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from . import services
from .models import (
    Shift,
    ShiftOffer,
    SignupInviteLink,
    SignupInviteLinkRedemption,
)

# Role intent (link/UI words) -> ShiftOffer.Role (stored words).
# "cook" is accepted as a synonym for host so older clients and
# the manual-signup vocabulary keep working.
ROLE_INTENT_TO_OFFER_ROLE = {
    SignupInviteLink.RoleIntent.ANY: None,
    SignupInviteLink.RoleIntent.HOST: ShiftOffer.Role.COOK,
    "cook": ShiftOffer.Role.COOK,
    SignupInviteLink.RoleIntent.CONTRIBUTOR: ShiftOffer.Role.CONTRIBUTOR,
    SignupInviteLink.RoleIntent.DELIVERY: ShiftOffer.Role.DELIVERY,
    ShiftOffer.Role.COOK_DELIVERY: ShiftOffer.Role.COOK_DELIVERY,
}
# Offer role -> public/UI role word.
OFFER_ROLE_TO_PUBLIC = {
    ShiftOffer.Role.COOK: "host",
    ShiftOffer.Role.CONTRIBUTOR: "contributor",
    ShiftOffer.Role.DELIVERY: "delivery",
    ShiftOffer.Role.COOK_DELIVERY: "host_delivery",
}
PUBLIC_ROLES = ("host", "contributor", "delivery")


class _ClaimLost(Exception):
    """Internal: the conditional uses-claim matched no row."""


class InviteLinkError(ValueError):
    """Redemption/landing failure with a stable API code."""

    def __init__(self, detail, code, status=409, extra=None):
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.status = status
        self.extra = extra or {}


def hash_token(raw_token):
    return hashlib.sha256(str(raw_token).encode()).hexdigest()


def normalize_role_intent(value):
    """'any' | 'host' | 'contributor' | 'delivery' (cook -> host)."""
    value = str(value or SignupInviteLink.RoleIntent.ANY).strip().lower()
    if value == "cook":
        value = SignupInviteLink.RoleIntent.HOST
    if value not in SignupInviteLink.RoleIntent.values:
        raise ValueError(
            "role_intent must be one of "
            f"{SignupInviteLink.RoleIntent.values}.")
    return value


def normalize_requested_role(value):
    """A redeem role pick -> ShiftOffer.Role, or None to use the
    link's intent. Accepts host/cook/contributor/delivery and
    host_delivery/cook_delivery."""
    if value is None or str(value).strip() == "":
        return None
    value = str(value).strip().lower()
    if value == "host_delivery":
        value = ShiftOffer.Role.COOK_DELIVERY
    role = ROLE_INTENT_TO_OFFER_ROLE.get(value)
    if role is None:
        raise InviteLinkError(
            "role must be host, contributor, or delivery.",
            code="invalid_role", status=400)
    return role


def default_expires_at(shift, now=None):
    """min(now + 7 days, end of the Signup date)."""
    now = now or timezone.now()
    signup_end = timezone.make_aware(
        datetime.combine(shift.date, time(23, 59, 59)))
    return min(now + timedelta(
        days=SignupInviteLink.DEFAULT_EXPIRY_DAYS), signup_end)


def invite_url(raw_token):
    """Shareable https link; the app deep link is the same path
    under the annalakshmi:// scheme (mobile handles both)."""
    base = (getattr(settings, "PUBLIC_INVITE_URL", "")
            or f"{settings.PUBLIC_BASE_URL.rstrip('/')}/invite")
    return f"{base.rstrip('/')}/{raw_token}"


def deep_link(raw_token):
    return f"annalakshmi://invite/{raw_token}"


def create_invite_link(shift, created_by=None, role_intent="any",
                       label="", max_uses=None, expires_at=None):
    """Create a link on the primary Signup. Returns (link, raw).

    The raw token exists only in this return value (share sheet);
    the row stores its hash. Past/cancelled Signups get no link.
    """
    primary = services.primary_of(shift)
    if primary.date < timezone.localdate():
        raise ValueError(
            "That Signup has passed, so an invite link can no "
            "longer be created for it.")
    if primary.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED):
        raise ValueError("This Signup is no longer open.")
    if max_uses is None:
        max_uses = SignupInviteLink.DEFAULT_MAX_USES
    try:
        max_uses = int(max_uses)
    except (TypeError, ValueError):
        raise ValueError("max_uses must be a whole number.") from None
    if max_uses < 1:
        raise ValueError("max_uses must be at least 1.")
    raw = secrets.token_urlsafe(32)
    link = SignupInviteLink.objects.create(
        shift=primary,
        program=primary.shelter.program,
        token_hash=hash_token(raw),
        role_intent=normalize_role_intent(role_intent),
        label=str(label or "").strip()[:160],
        expires_at=expires_at or default_expires_at(primary),
        max_uses=max_uses,
        created_by=created_by)
    return link, raw


def shared_link_token(link_id):
    """Raw token for a shared link, derived from its id.

    HMAC-SHA256 keyed by SECRET_KEY over a purpose string + the
    link id, urlsafe-base64 without padding (43 chars, same shape
    as the random tokens). Nothing plaintext is stored: the row
    keeps hash_token(this), and a reuse tap recomputes it. The
    link id alone reveals nothing without SECRET_KEY. Rotating
    SECRET_KEY changes the derived token; get_or_create then
    re-hashes the row so the returned URL works (the old URL
    stops working, as it would for sessions on rotation).
    """
    digest = hmac.new(
        settings.SECRET_KEY.encode(),
        f"annalakshmi-shared-invite-link:{link_id}".encode(),
        hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def get_or_create_shared_invite_link(shift, created_by=None):
    """Create-or-reuse THE shared link for a Signup.

    Returns (link, raw_token, reused). One active shared link per
    primary Signup (linked shelters resolve to the primary):
    later taps return the same link and URL with reused=True and
    no new row, so resharing never invalidates an earlier
    message. A revoked or expired shared link is left as history
    and the next tap mints a fresh link/token. Any role, expires
    365 days from creation, unlimited uses, auto label; there is
    no label/max-uses input. Past/cancelled Signups get no link,
    same as create_invite_link.

    The primary Signup row is locked for the check + create so
    two simultaneous first taps cannot mint two shared links.
    """
    primary = services.primary_of(shift)
    if primary.date < timezone.localdate():
        raise ValueError(
            "That Signup has passed, so an invite link can no "
            "longer be created for it.")
    if primary.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED):
        raise ValueError("This Signup is no longer open.")
    with transaction.atomic():
        # Serialize first taps per Signup (no-op lock on SQLite,
        # a row lock on Postgres staging).
        Shift.objects.select_for_update().filter(pk=primary.pk).first()
        link = (SignupInviteLink.objects
                .filter(shift=primary, is_shared=True,
                        revoked_at__isnull=True,
                        expires_at__gt=timezone.now())
                .order_by("-created_at").first())
        if link is not None:
            raw = shared_link_token(link.id)
            if link.token_hash != hash_token(raw):
                # SECRET_KEY rotated since creation: re-hash so
                # the URL we hand back is the one that resolves.
                link.token_hash = hash_token(raw)
                link.save(update_fields=["token_hash", "updated_at"])
            return link, raw, True
        link_id = uuid.uuid4()
        raw = shared_link_token(link_id)
        link = SignupInviteLink.objects.create(
            id=link_id,
            shift=primary,
            program=primary.shelter.program,
            token_hash=hash_token(raw),
            role_intent=SignupInviteLink.RoleIntent.ANY,
            label=SignupInviteLink.SHARED_LABEL,
            is_shared=True,
            expires_at=timezone.now() + timedelta(
                days=SignupInviteLink.SHARED_EXPIRY_DAYS),
            max_uses=None,
            created_by=created_by)
        return link, raw, False


def resolve_invite_link(raw_token):
    """Link for a raw token, or None. Unknown and malformed
    tokens are indistinguishable (no enumeration)."""
    if not raw_token or len(str(raw_token)) > 200:
        return None
    return (SignupInviteLink.objects
            .select_related("shift", "shift__shelter",
                            "shift__shelter__program", "program",
                            "created_by")
            .filter(token_hash=hash_token(raw_token)).first())


def open_roles(primary):
    """Public role words still open on the primary Signup."""
    roles = []
    if services.slot_open(primary, ShiftOffer.Role.COOK):
        roles.append("host")
    if services.slot_open(primary, ShiftOffer.Role.CONTRIBUTOR):
        roles.append("contributor")
    if services.slot_open(primary, ShiftOffer.Role.DELIVERY):
        roles.append("delivery")
    return roles


def public_landing_payload(link, signed_in=False):
    """No-login landing: safe fields only, built one by one.

    Date, shelters (name + meals), total meals, roles still
    open, role intent, link status. No personal data before
    sign-in (3-ring privacy, Kamal Dec 31 2026): never a name,
    address, phone, contact, or payment handle. The host
    family name appears right after sign-in (Ring 1).
    """
    primary = services.primary_of(link.shift)
    grouped = services.grouped_shifts(primary)
    host_name = None
    if signed_in:
        # Post-auth confirmation card is Ring 1: host family
        # name visible, as on any Signup card.
        from apps.core.utils import (
            display_name,
            is_placeholder_family_name,
        )

        host = services.slot_family(primary, "cook")
        if host is not None and not is_placeholder_family_name(
                host.name):
            host_name = display_name(host.name)
    return {
        "date": primary.date.isoformat(),
        "shelters": [{"name": g.shelter.name,
                      "meals_needed": g.meals_needed}
                     for g in grouped],
        "total_meals": sum(g.meals_needed for g in grouped),
        "open_roles": open_roles(primary),
        "host_family_name": host_name,
        "role_intent": link.role_intent,
        "label": link.label,
        "status": link.status,
        "expires_at": link.expires_at.isoformat(),
    }


def organizer_link_payload(link, raw_token=None):
    """Organizer list row. The raw token/URLs appear only in the
    create/rotate response that minted them, never in a list."""
    payload = {
        "id": str(link.id),
        "shift_id": str(link.shift_id),
        "role_intent": link.role_intent,
        "label": link.label,
        "is_shared": link.is_shared,
        "status": link.status,
        "expires_at": link.expires_at.isoformat(),
        # Null max_uses / remaining_uses = unlimited (shared link).
        "max_uses": link.max_uses,
        "uses": link.uses,
        "remaining_uses": (None if link.max_uses is None
                           else max(link.max_uses - link.uses, 0)),
        "revoked_at": (link.revoked_at.isoformat()
                       if link.revoked_at else None),
        "created_by": (link.created_by.name
                       if link.created_by_id else None),
        "created_at": link.created_at.isoformat(),
        "redemptions": [{
            "id": str(row.id),
            "family_id": str(row.family_id) if row.family_id else None,
            "family_name": (row.family.name if row.family_id else None),
            "role": OFFER_ROLE_TO_PUBLIC.get(row.role, row.role or None),
            "outcome": row.outcome,
            "joined_program": row.joined_program,
            "created_at": row.created_at.isoformat(),
        } for row in link.redemptions.select_related("family")
            .order_by("-created_at")[:50]],
    }
    if raw_token:
        payload["token"] = raw_token
        payload["url"] = invite_url(raw_token)
        payload["deep_link"] = deep_link(raw_token)
    return payload


def revoke_invite_link(link):
    if link.revoked_at is None:
        link.revoked_at = timezone.now()
        link.save(update_fields=["revoked_at", "updated_at"])
    return link


def rotate_invite_link(link):
    """New token for the same link settings; the old token stops
    working immediately. Uses/expiry/label/intent are kept, and
    rotating a revoked link does not un-revoke it.

    A shared link's token is derived from its id, so rotating it
    means retiring that row and minting the Signup's fresh shared
    link (new id/token, same one-tap contract)."""
    if link.is_shared:
        if link.revoked_at is not None:
            return link, shared_link_token(link.id)
        revoke_invite_link(link)
        fresh, raw, _reused = get_or_create_shared_invite_link(
            link.shift, created_by=link.created_by)
        return fresh, raw
    raw = secrets.token_urlsafe(32)
    link.token_hash = hash_token(raw)
    link.save(update_fields=["token_hash", "updated_at"])
    return link, raw


def _audit(link, family, user, role, outcome, joined_program=False,
           offer=None):
    return SignupInviteLinkRedemption.objects.create(
        link=link, family=family, user=user, role=role or "",
        outcome=outcome, joined_program=joined_program, offer=offer)


def _inactive_error(link):
    status = link.status
    detail = {
        "revoked": "This invite link has been turned off. "
                   "Please ask the organizer for a new link.",
        "expired": "This invite link has expired. "
                   "Please ask the organizer for a new link.",
        "exhausted": "This invite link has reached its limit. "
                     "Please ask the organizer for a new link.",
    }.get(status, "This invite link is no longer active.")
    return InviteLinkError(detail, code=f"link_{status}", status=410,
                           extra={"link_status": status})


def _alternate_payload(primary):
    """Other future dates for the same shelter (info only;
    never a silent waitlist)."""
    rows = (Shift.objects.filter(
        shelter=primary.shelter, date__gt=primary.date,
        primary_shift__isnull=True)
        .exclude(status__in=[Shift.Status.COMPLETED,
                             Shift.Status.CANCELLED])
        .order_by("date")[:3])
    return [{
        "shift_id": str(shift.id),
        "date": shift.date.isoformat(),
        "shelter_name": shift.shelter.name,
        "open_roles": open_roles(shift),
    } for shift in rows]


def _filled_error(primary, role):
    public_role = OFFER_ROLE_TO_PUBLIC.get(role, role)
    contributor_open = services.slot_open(
        primary, ShiftOffer.Role.CONTRIBUTOR)
    return InviteLinkError(
        f"The {public_role.replace('_', ' + ')} role for this "
        "Signup is already filled."
        + (" You can still join as a contributor, or pick "
           "another date." if contributor_open
           else " Another date may still be open."),
        code="role_filled", status=409,
        extra={
            "filled_role": public_role,
            "open_roles": open_roles(primary),
            "contributor_open": contributor_open,
            "alternates": _alternate_payload(primary),
        })


def _ensure_program_membership(link, family, user):
    """Join (or reactivate) program membership. Returns True when
    this redemption created/reactivated it. The invite link is
    the organizer's authorization to join."""
    from apps.programs.models import ProgramMembership

    membership, created = ProgramMembership.objects.get_or_create(
        program=link.program, family=family,
        defaults={"status": ProgramMembership.Status.ACTIVE,
                  "joined_via": "invite_link", "added_by": user})
    if created:
        return True
    if membership.status != ProgramMembership.Status.ACTIVE:
        membership.status = ProgramMembership.Status.ACTIVE
        membership.joined_via = "invite_link"
        membership.save(update_fields=[
            "status", "joined_via", "updated_at"])
        return True
    return False


def redeem_invite_link(raw_token, user, family, role=None):
    link = resolve_invite_link(raw_token)
    if link is None:
        raise InviteLinkError(
            "This invite link is not valid. Please ask the "
            "organizer for a new link.",
            code="link_not_found", status=404)
    return redeem_invite_link_row(link, user, family, role=role)


def redeem_invite_link_row(link, user, family, role=None):
    """Accept an open role through a link. Returns a result dict.

    The claim + membership + team join run in one transaction:
    uses is claimed with a conditional update (uses < max_uses)
    before the join, and any failure rolls the claim back, so
    max_uses can never be overshot and a filled role never burns
    a use. Failure audits are written outside that transaction
    so they survive the rollback. Blocked families are refused
    (and audited) before any use is claimed.
    """
    from apps.programs.access import (
        BlockedNumberError,
        ensure_family_not_blocked,
        user_blocked,
    )

    primary = services.primary_of(link.shift)
    if family is None:
        raise InviteLinkError(
            "Register your family first, then open this invite "
            "link again to join the Signup team.",
            code="family_required", status=400)
    requested = normalize_requested_role(role)
    intent_role = ROLE_INTENT_TO_OFFER_ROLE.get(link.role_intent)
    chosen = requested or intent_role
    if chosen is None:
        raise InviteLinkError(
            "Pick a role to join this Signup: host, contributor, "
            "or delivery.",
            code="role_required", status=400,
            extra={"open_roles": open_roles(primary),
                   "role_intent": link.role_intent})
    # A specific-intent link redeems for that role, with one
    # exception: if that role filled meanwhile, joining as a
    # contributor is offered instead (never a waitlist).
    contributor_fallback = (
        chosen == ShiftOffer.Role.CONTRIBUTOR
        and intent_role is not None
        and not services.slot_open(primary, intent_role))
    if intent_role is not None and chosen != intent_role \
            and not contributor_fallback:
        raise InviteLinkError(
            f"This invite link is for the "
            f"{OFFER_ROLE_TO_PUBLIC.get(intent_role, intent_role)} "
            "role. Please ask the organizer for a link for "
            "another role.",
            code="role_not_in_intent", status=400,
            extra={"role_intent": link.role_intent,
                   "open_roles": open_roles(primary)})
    if not link.is_active:
        _audit(link, family, user, chosen,
               SignupInviteLinkRedemption.Outcome.LINK_INACTIVE)
        raise _inactive_error(link)
    # Blocked check before claiming a use (family-wide + the
    # signed-in number itself).
    try:
        ensure_family_not_blocked(link.program, family)
        if user_blocked(link.program, user, family):
            raise BlockedNumberError(
                "This number is blocked from signups, so it "
                "cannot host, join, or deliver. Please contact "
                "an organizer.")
    except BlockedNumberError as exc:
        _audit(link, family, user, chosen,
               SignupInviteLinkRedemption.Outcome.BLOCKED)
        raise InviteLinkError(str(exc), code="number_blocked",
                              status=403) from None
    # Already on the team: one tap lands them back on their
    # Signup, no use burned, no duplicate row.
    existing = [o for o in services.accepted_offers(primary)
                if o.family_id == family.id]
    if existing:
        offer = existing[0]
        _audit(link, family, user, offer.role,
               SignupInviteLinkRedemption.Outcome.ALREADY_TEAM,
               offer=offer)
        return _result(link, primary, offer, already_team=True,
                       joined_program=False)
    if primary.date < timezone.localdate() or primary.status in (
            Shift.Status.COMPLETED, Shift.Status.CANCELLED):
        raise InviteLinkError(
            "This Signup is no longer open.",
            code="signup_closed", status=409,
            extra={"alternates": _alternate_payload(primary)})
    if not services.slot_open(primary, chosen):
        _audit(link, family, user, chosen,
               SignupInviteLinkRedemption.Outcome.ROLE_FILLED)
        raise _filled_error(primary, chosen)
    # Claim one use + join program + join team, atomically. The
    # conditional update is the max-uses guard even when two
    # redemptions race; confirm_self_signup locks the shift and
    # re-checks the slot, so a host/delivery race loser rolls
    # the whole claim back and gets the filled-role offer.
    try:
        with transaction.atomic():
            claimed = (SignupInviteLink.objects
                       .filter(pk=link.pk, revoked_at__isnull=True,
                               expires_at__gt=timezone.now())
                       .filter(Q(max_uses__isnull=True)
                               | Q(uses__lt=F("max_uses")))
                       .update(uses=F("uses") + 1,
                               updated_at=timezone.now()))
            if not claimed:
                raise _ClaimLost
            joined_program = _ensure_program_membership(
                link, family, user)
            application = services.confirm_self_signup(
                primary, family, chosen, actor=user,
                source=ShiftOffer.Source.LINK)
            offer = (ShiftOffer.objects.filter(
                shift=services.primary_of(application.shift),
                family=family, status=ShiftOffer.Status.ACCEPTED)
                .order_by("-responded_at").first())
            if offer is not None \
                    and offer.source != ShiftOffer.Source.LINK:
                offer.source = ShiftOffer.Source.LINK
                offer.save(update_fields=["source", "updated_at"])
            _audit(link, family, user, chosen,
                   SignupInviteLinkRedemption.Outcome.ACCEPTED,
                   joined_program=joined_program, offer=offer)
    except _ClaimLost:
        link.refresh_from_db()
        _audit(link, family, user, chosen,
               SignupInviteLinkRedemption.Outcome.LINK_INACTIVE)
        raise _inactive_error(link) from None
    except BlockedNumberError as exc:
        _audit(link, family, user, chosen,
               SignupInviteLinkRedemption.Outcome.BLOCKED)
        raise InviteLinkError(str(exc), code="number_blocked",
                              status=403) from None
    except ValueError:
        _audit(link, family, user, chosen,
               SignupInviteLinkRedemption.Outcome.ROLE_FILLED)
        raise _filled_error(primary, chosen) from None
    link.refresh_from_db()
    # Invite-link status: the link creator hears it was used
    # (organizers + team are notified by confirm_self_signup).
    creator = getattr(link, "created_by", None)
    if creator is not None and creator.id != user.id:
        from apps.communications.providers import (
            first_name,
            send_whatsapp,
            template_param_text,
        )

        uses_text = (f"{link.uses} use"
                     f"{'s' if link.uses != 1 else ''} so far"
                     if link.max_uses is None
                     else f"{link.uses} of {link.max_uses} uses")
        body = (f"{family.name} joined {primary.shelter.name} on "
                f"{primary.date:%b %d} through your invite link "
                f"({chosen.replace('_', ' + ')}). The link has "
                f"{uses_text}.")
        try:
            send_whatsapp(
                creator.phone or "", "", body=body,
                payload={"template_params": [
                    first_name(getattr(creator, "name", "")),
                    template_param_text(body)]},
                user=creator, reference_type="signup_invite_link",
                reference_id=link.id, program=link.program,
                template_kind="organizer_alert",
                dedupe_key=f"invite_link_redeemed:{link.id}:"
                           f"{family.id}")
        except Exception:
            pass
    return _result(link, services.primary_of(application.shift),
                   offer, already_team=False,
                   joined_program=joined_program)


def _result(link, primary, offer, already_team, joined_program):
    return {
        "detail": ("Your family is already on this Signup team."
                   if already_team else
                   "You are confirmed for this Signup. "
                   "Welcome to the team!"),
        "shift_id": str(primary.id),
        "date": primary.date.isoformat(),
        "shelter_name": primary.shelter.name,
        "role": OFFER_ROLE_TO_PUBLIC.get(
            offer.role if offer else "", offer.role if offer else None),
        "offer_id": str(offer.id) if offer else None,
        "already_team": already_team,
        "joined_program": joined_program,
        "link_status": link.status,
        "uses": link.uses,
        "max_uses": link.max_uses,
    }
