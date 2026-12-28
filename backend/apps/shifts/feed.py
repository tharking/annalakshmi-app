"""Sewa Feed: privacy-safe program activity cards.

Emission is best-effort (a savepoint, failures logged and swallowed)
so feed instrumentation can never break hosting, joining, delivery,
or any other domain action. Headlines/details/payloads are generated
here from an allowlist: family display names, shelter names, dates,
meal totals, menu names and counts only. Payment handles/amounts,
phones/emails, addresses/ZIP, shelter contact/notes, member/minor
names, raw attendees/captions, supply line keys/quantities and
free-text reasons never enter a card.
"""
import base64
import binascii
import json
import logging
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

from django.db import transaction
from django.http import Http404
from django.utils import timezone

from apps.core.permissions import get_user_family
from apps.core.utils import display_name, photo_public_url, public_media_url

from .models import FeedComment, FeedEvent, FeedHeart, Photo, Shift

logger = logging.getLogger(__name__)

_suppressed = ContextVar("sewa_feed_suppressed", default=False)


@contextmanager
def feed_suppressed():
    """Suppress feed emission (simulation links, seed/demo runs)."""
    token = _suppressed.set(True)
    try:
        yield
    finally:
        _suppressed.reset(token)


def feed_is_suppressed():
    return bool(_suppressed.get())


# --- payload allowlist / scrubbing -----------------------------------

_PAYLOAD_KEYS = {
    "role", "slot", "count", "total_meals", "date", "first_date",
    "last_date", "shelter_name", "linked_shelter_names", "menu_names",
    "actor_label",
}
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(?:\+?1[\s().-]*)?(?:\d[\s().-]*){10,}")


def _safe_text(value, limit=240):
    text = " ".join(str(value or "").split())[:limit]
    # Generated text should never contain these; scrub defensively so
    # a shelter/menu/family name can never leak contact details.
    text = _EMAIL_RE.sub("", text)
    if _PHONE_RE.search(text):
        text = _PHONE_RE.sub("", text)
    return " ".join(text.split())[:limit]


def sanitize_payload(payload):
    out = {}
    for key, value in (payload or {}).items():
        if key not in _PAYLOAD_KEYS:
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            out[key] = value
        elif isinstance(value, (list, tuple)):
            items = [_safe_text(v, 160) for v in value[:12]]
            out[key] = [v for v in items if v]
        elif value is not None:
            text = _safe_text(value, 160)
            if text:
                out[key] = text
    return out


def family_display(family):
    return display_name(getattr(family, "name", "")) if family else ""


def _avatar_url(user):
    """Uploaded profile picture of an adult login, else None.

    Minors have no login; if a member row linked to this user is
    flagged minor, never show a picture.
    """
    if user is None or not getattr(user, "profile_picture", None):
        return None
    member = getattr(user, "family_member", None)
    if member is not None and getattr(member, "is_minor", False):
        return None
    try:
        return public_media_url(user.profile_picture.url)
    except Exception:
        return None


def _family_avatar_url(family):
    if family is None:
        return None
    members = getattr(family, "_prefetched_objects_cache", {}).get(
        "members")
    if members is None:
        members = list(family.members.select_related("user").all())
    adults = [m for m in members if not m.is_minor and m.user_id]
    adults.sort(key=lambda m: (not m.is_primary, m.name or ""))
    for member in adults:
        url = _avatar_url(member.user)
        if url:
            return url
    return None


def _date_label(value):
    return value.strftime("%b %d, %Y") if value else ""


def _shift_program(shift):
    return shift.shelter.program if shift is not None else None


def _primary(shift):
    if shift is None:
        return None
    from . import services

    return services.primary_of(shift)


def _grouped(shift):
    if shift is None:
        return []
    from . import services

    return services.grouped_shifts(_primary(shift))


def _linked_names(shift):
    return [g.shelter.name for g in _grouped(shift)[1:]]


def _total_meals(shift):
    return sum(g.meals_needed for g in _grouped(shift)) if shift else 0


def _actor_user_for_family(actor, family):
    """Avatar user only when the actor belongs to the actor family,
    so an organizer assigning a family is not shown as that family."""
    if actor is None or family is None:
        return None
    actor_family = get_user_family(actor)
    return actor if actor_family is not None \
        and actor_family.id == family.id else None


# --- emission ---------------------------------------------------------

def emit_event(program, kind, headline, detail="", shift=None,
               actor_family=None, actor_user=None, payload=None,
               dedupe_key="", coalesce_key="",
               coalesce_window_hours=24, photos=(), occurred_at=None,
               count_increment=None):
    """Create (or dedupe/coalesce) one feed card. Best-effort.

    Returns the FeedEvent or None (suppressed, demo actor, or a
    failure that was logged and swallowed inside a savepoint).
    ``{count}`` in headline/detail is replaced with the coalesced
    total count.
    """
    if program is None or feed_is_suppressed():
        return None
    if actor_family is not None and getattr(actor_family, "is_demo",
                                            False):
        return None
    if shift is not None:
        shift = _primary(shift) if kind != FeedEvent.Kind.SHELTER_UNLINKED \
            else shift
        if shift.shelter.program_id != program.id:
            return None
    occurred = occurred_at or timezone.now()
    payload = sanitize_payload(payload)
    photos = [p for p in (photos or ()) if p is not None
              and getattr(p, "consent_confirmed", False)]
    try:
        with transaction.atomic():
            if dedupe_key:
                existing = FeedEvent.objects.filter(
                    program=program, dedupe_key=dedupe_key).first()
                if existing is not None:
                    _attach_photos(existing, photos)
                    return existing
            existing = None
            if coalesce_key:
                since = occurred - timedelta(
                    hours=coalesce_window_hours)
                existing = (FeedEvent.objects.filter(
                    program=program, coalesce_key=coalesce_key,
                    hidden_at__isnull=True,
                    last_activity_at__gte=since)
                    .order_by("-last_activity_at", "-id").first())
            if existing is not None:
                increment = count_increment
                if increment is None:
                    increment = payload.get("count", 1)
                if photos:
                    attached = set(existing.photos.values_list(
                        "id", flat=True))
                    increment = len([p for p in photos
                                     if p.id not in attached])
                total = int((existing.payload or {}).get("count") or 0) \
                    + int(increment or 0)
                merged = dict(existing.payload or {})
                merged.update(payload)
                if total:
                    merged["count"] = total
                existing.kind = kind
                existing.headline = _safe_text(
                    headline.replace("{count}", str(total)))
                existing.detail = _safe_text(
                    detail.replace("{count}", str(total)), 500)
                existing.payload = sanitize_payload(merged)
                if occurred > existing.last_activity_at:
                    existing.last_activity_at = occurred
                existing.save(update_fields=[
                    "kind", "headline", "detail", "payload",
                    "last_activity_at", "updated_at"])
                _attach_photos(existing, photos)
                return existing
            total = int(payload.get("count") or count_increment or 0)
            if total and "count" not in payload:
                payload["count"] = total
            event = FeedEvent.objects.create(
                program=program, shift=shift,
                actor_family=actor_family, actor_user=actor_user,
                kind=kind,
                headline=_safe_text(
                    headline.replace("{count}", str(total))),
                detail=_safe_text(
                    detail.replace("{count}", str(total)), 500),
                payload=payload, dedupe_key=dedupe_key or "",
                coalesce_key=coalesce_key or "",
                last_activity_at=occurred)
            if occurred_at is not None:
                FeedEvent.objects.filter(pk=event.pk).update(
                    created_at=occurred, updated_at=occurred,
                    last_activity_at=occurred)
                event.created_at = occurred
                event.updated_at = occurred
            _attach_photos(event, photos)
            return event
    except Exception:
        logger.exception("sewa feed emit failed kind=%s", kind)
        return None


def _attach_photos(event, photos):
    """Attach consented photos that belong to this program/Signup."""
    valid = []
    for photo in photos or ():
        if not getattr(photo, "consent_confirmed", False):
            continue
        photo_program_id = None
        if photo.shift_id:
            photo_program_id = photo.shift.shelter.program_id
            if event.shift_id:
                primary = _primary(photo.shift)
                grouped_ids = {g.id for g in _grouped(event.shift)}
                if primary.id != event.shift_id \
                        and photo.shift_id not in grouped_ids:
                    continue
        elif photo.party_id:
            party = photo.party
            photo_program_id = party.program_id or (
                party.shift.shelter.program_id if party.shift_id
                else None)
        if photo_program_id is not None \
                and photo_program_id != event.program_id:
            continue
        valid.append(photo)
    if valid:
        event.photos.add(*valid)


def emit_signup_created(shift, actor_user=None, shifts=None):
    """Single Signup, or one coalesced card per bulk-generate call
    for one shelter (``shifts`` = every shift that call created)."""
    created = list(shifts or ([shift] if shift else []))
    if not created:
        return None
    created.sort(key=lambda s: s.date)
    first = created[0]
    program = _shift_program(first)
    actor_family = get_user_family(actor_user) if actor_user else None
    # An organizer creating Signups is not the actor family.
    if actor_family is not None:
        from apps.programs.permissions import roles_for_program

        if roles_for_program(actor_user, program)["is_organizer"]:
            actor_family = None
    if len(created) == 1:
        return emit_event(
            program, FeedEvent.Kind.SIGNUP_CREATED,
            f"New Signup at {first.shelter.name}",
            f"{_date_label(first.date)} · {first.meals_needed} meals",
            shift=first, actor_family=actor_family,
            actor_user=actor_user if actor_family else None,
            payload={"date": first.date.isoformat(),
                     "shelter_name": first.shelter.name,
                     "total_meals": first.meals_needed,
                     "actor_label": "Organizer" if actor_user
                     and not actor_family else ""},
            dedupe_key=f"signup_created:{first.id}")
    return emit_event(
        program, FeedEvent.Kind.SIGNUP_CREATED,
        f"{{count}} new Signups at {first.shelter.name}",
        f"{_date_label(created[0].date)} to "
        f"{_date_label(created[-1].date)} · "
        f"{first.meals_needed} meals each",
        shift=first, actor_family=actor_family,
        actor_user=actor_user if actor_family else None,
        payload={"count": len(created),
                 "first_date": created[0].date.isoformat(),
                 "last_date": created[-1].date.isoformat(),
                 "shelter_name": first.shelter.name,
                 "total_meals": first.meals_needed,
                 "actor_label": "Organizer" if actor_user
                 and not actor_family else ""},
        dedupe_key=(f"signup_created_bulk:{first.shelter_id}:"
                    f"{created[0].date}:{created[-1].date}:"
                    f"{len(created)}"))


_ROLE_KIND = {
    "cook": FeedEvent.Kind.HOST_JOINED,
    "cook_delivery": FeedEvent.Kind.HOST_JOINED,
    "contributor": FeedEvent.Kind.CONTRIBUTOR_JOINED,
    "delivery": FeedEvent.Kind.DELIVERY_JOINED,
}
_ROLE_LABEL = {
    "cook": "host", "cook_delivery": "host + delivery",
    "contributor": "contributor", "delivery": "delivery",
}


def emit_joined(shift, family, role, actor=None, occurred_at=None):
    primary = _primary(shift)
    name = family_display(family)
    shelter = primary.shelter.name
    if role in ("cook", "cook_delivery"):
        headline = f"{name} will host {shelter}"
    elif role == "delivery":
        headline = f"{name} will deliver for {shelter}"
    else:
        headline = f"{name} joined as a contributor for {shelter}"
    linked = _linked_names(primary)
    detail = f"{_date_label(primary.date)} · {_total_meals(primary)} meals"
    if linked:
        detail += f" · with {', '.join(linked)}"
    return emit_event(
        _shift_program(primary), _ROLE_KIND.get(
            role, FeedEvent.Kind.CONTRIBUTOR_JOINED),
        headline, detail, shift=primary, actor_family=family,
        actor_user=_actor_user_for_family(actor, family),
        payload={"role": role, "date": primary.date.isoformat(),
                 "shelter_name": shelter,
                 "linked_shelter_names": linked,
                 "total_meals": _total_meals(primary)},
        occurred_at=occurred_at)


def emit_party_joined(join, occurred_at=None):
    party = join.party
    shift = _primary(party.shift) if party.shift_id else None
    program = party.program or _shift_program(shift)
    if program is None:
        return None
    name = family_display(join.family)
    host = family_display(party.host_family)
    detail = _date_label(party.date)
    if host:
        detail += f" · hosted by {host}"
    if shift is not None:
        detail += f" · {shift.shelter.name}"
    return emit_event(
        program, FeedEvent.Kind.PARTY_JOINED,
        f"{name} joined the cooking party", detail, shift=shift,
        actor_family=join.family,
        payload={"date": party.date.isoformat(),
                 "shelter_name": shift.shelter.name if shift else "",
                 "total_meals": _total_meals(shift) if shift else 0},
        dedupe_key=f"party_joined:{join.id}",
        occurred_at=occurred_at or join.responded_at)


def emit_slot_reopened(shift, role, actor=None):
    """Neutral card: never names the family that left."""
    primary = _primary(shift)
    label = {"cook": "Host", "cook_delivery": "Host + delivery",
             "delivery": "Delivery",
             "contributor": "Contributor"}.get(role, "Volunteer")
    return emit_event(
        _shift_program(primary), FeedEvent.Kind.SLOT_REOPENED,
        f"{label} spot reopened at {primary.shelter.name}",
        f"{_date_label(primary.date)} · needs a family",
        shift=primary, actor_family=None, actor_user=None,
        payload={"role": role, "slot": label.lower(),
                 "date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "total_meals": _total_meals(primary),
                 "actor_label": "Organizer"},
        coalesce_key=f"slot_reopened:{primary.date}:{role}",
        coalesce_window_hours=2, count_increment=1)


def emit_shelter_linked(primary, linked, family=None, actor=None):
    primary = _primary(primary)
    names = [s.shelter.name for s in linked]
    if not names:
        return None
    return emit_event(
        _shift_program(primary), FeedEvent.Kind.SHELTER_LINKED,
        f"{', '.join(names)} linked to the "
        f"{primary.shelter.name} Signup",
        f"{_date_label(primary.date)} · {_total_meals(primary)} meals "
        f"in total",
        shift=primary, actor_family=family,
        actor_user=_actor_user_for_family(actor, family),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "linked_shelter_names": _linked_names(primary),
                 "total_meals": _total_meals(primary),
                 "count": len(names)},
        dedupe_key="shelter_linked:{}:{}".format(
            primary.id, ",".join(sorted(str(s.id) for s in linked))))


def emit_shelter_unlinked(unlinked, primary, actor=None, host=None):
    actor_family = get_user_family(actor) if actor else None
    if actor_family is not None and host is not None \
            and actor_family.id != host.id:
        # Organizer unlinking: do not present them as the host.
        actor_family = None
    return emit_event(
        _shift_program(unlinked), FeedEvent.Kind.SHELTER_UNLINKED,
        f"{unlinked.shelter.name} unlinked from the grouped Signup",
        f"{_date_label(unlinked.date)} · needs a family · "
        f"{unlinked.meals_needed} meals",
        shift=unlinked, actor_family=actor_family,
        actor_user=actor if actor_family else None,
        payload={"date": unlinked.date.isoformat(),
                 "shelter_name": unlinked.shelter.name,
                 "total_meals": unlinked.meals_needed,
                 "actor_label": "Organizer" if actor
                 and not actor_family else ""})


def emit_supplies_opened(shift, actor=None, occurred_at=None):
    primary = _primary(shift)
    from . import services

    host = services.slot_family(primary, "cook")
    return emit_event(
        _shift_program(primary), FeedEvent.Kind.SUPPLIES_OPENED,
        f"Supplies list opened for {primary.shelter.name}",
        f"Team families can claim supplies for "
        f"{_date_label(primary.date)}.",
        shift=primary, actor_family=host,
        actor_user=_actor_user_for_family(actor, host),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "total_meals": _total_meals(primary)},
        dedupe_key=f"supplies_opened:{primary.id}",
        occurred_at=occurred_at)


def emit_menu(shift, actor=None, before_names=(), before_mode="",
              occurred_at=None):
    """Menu set/updated (+ supplies opened on entering in_app).

    No card when the menu names and mode did not actually change,
    so retries are silent. Custom menu text is a menu name chosen
    by the host for the team; it is shown like any menu name.
    """
    primary = _primary(shift)
    names = [m.name for m in primary.menu_items.all()]
    before = list(before_names or ())
    mode = primary.menu_mode
    if names == before and mode == before_mode:
        return None
    from . import services

    host = services.slot_family(primary, "cook")
    if mode == "outside_app":
        headline = f"Menu will be planned outside the app for " \
                   f"{primary.shelter.name}"
        detail = _date_label(primary.date)
        kind = FeedEvent.Kind.MENU_UPDATED
    elif mode == "unset":
        headline = f"Menu choice reset for {primary.shelter.name}"
        detail = _date_label(primary.date)
        kind = FeedEvent.Kind.MENU_UPDATED
    else:
        kind = FeedEvent.Kind.MENU_SET if not before \
            else FeedEvent.Kind.MENU_UPDATED
        verb = "set" if kind == FeedEvent.Kind.MENU_SET else "updated"
        headline = f"Menu {verb} for {primary.shelter.name}"
        detail = ", ".join(names) if names else _date_label(primary.date)
    event = emit_event(
        _shift_program(primary), kind, headline, detail,
        shift=primary, actor_family=host,
        actor_user=_actor_user_for_family(actor, host),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "menu_names": names,
                 "total_meals": _total_meals(primary)},
        coalesce_key=f"menu:{primary.id}", coalesce_window_hours=6,
        occurred_at=occurred_at)
    if mode == "in_app" and before_mode != "in_app":
        emit_supplies_opened(primary, actor=actor,
                             occurred_at=occurred_at)
    return event


def maybe_emit_contributions_opened(shift, actor=None,
                                    occurred_at=None):
    """Host + payment handles on file = contributions open.

    The card says contributions are open and names the host family
    only; handles themselves never enter the feed.
    """
    primary = _primary(shift)
    if primary is None or primary.status in (
            Shift.Status.COMPLETED, Shift.Status.CANCELLED):
        return None
    from . import services

    host = services.slot_family(primary, "cook")
    if host is None or not (host.zelle_handle or host.venmo_handle
                            or host.paypal_handle):
        return None
    return emit_event(
        _shift_program(primary), FeedEvent.Kind.CONTRIBUTIONS_OPENED,
        f"Contributions opened for {primary.shelter.name}",
        f"{family_display(host)} is hosting on "
        f"{_date_label(primary.date)}. Join the team to contribute.",
        shift=primary, actor_family=host,
        actor_user=_actor_user_for_family(actor, host),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "total_meals": _total_meals(primary)},
        dedupe_key=f"contributions_opened:{primary.id}",
        occurred_at=occurred_at)


def emit_supply(shift, family, actor=None, contributed=False,
                occurred_at=None):
    primary = _primary(shift)
    kind = FeedEvent.Kind.SUPPLY_CONTRIBUTED if contributed \
        else FeedEvent.Kind.SUPPLY_CLAIMED
    verb = "contributed supplies" if contributed else "claimed supplies"
    return emit_event(
        _shift_program(primary), kind,
        f"{family_display(family)} {verb} for {primary.shelter.name}",
        f"{{count}} supplies item(s) for {_date_label(primary.date)}.",
        shift=primary, actor_family=family,
        actor_user=_actor_user_for_family(actor, family),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "total_meals": _total_meals(primary)},
        coalesce_key=f"supply:{kind}:{primary.id}:{family.id}",
        coalesce_window_hours=12, count_increment=1,
        occurred_at=occurred_at)


def emit_photos(shift, photos, actor_family=None, actor_user=None,
                party=None, program=None, occurred_at=None):
    consented = [p for p in (photos or ())
                 if getattr(p, "consent_confirmed", False)]
    if not consented:
        return None
    primary = _primary(shift) if shift else None
    if program is None:
        program = _shift_program(primary) or (
            party.program if party else None)
    if program is None:
        return None
    where = primary.shelter.name if primary else "the cooking party"
    when = primary.date if primary else (party.date if party else None)
    actor_key = actor_family.id if actor_family else (
        actor_user.id if actor_user else "team")
    return emit_event(
        program, FeedEvent.Kind.PHOTOS_UPLOADED,
        f"Photos shared for {where}",
        "{count} photo(s) shared with consent"
        + (f" · {_date_label(when)}" if when else "") + ".",
        shift=primary, actor_family=actor_family,
        actor_user=actor_user,
        payload={"date": when.isoformat() if when else "",
                 "shelter_name": where if primary else "",
                 "total_meals": _total_meals(primary) if primary else 0},
        coalesce_key=f"photos:{primary.id if primary else party.id}"
                     f":{actor_key}",
        coalesce_window_hours=24, photos=consented,
        count_increment=len(consented), occurred_at=occurred_at)


def emit_delivered(run, actor=None, occurred_at=None):
    primary = _primary(run.shift)
    family = run.family
    meals = run.meals_delivered or _total_meals(primary)
    linked = _linked_names(primary)
    places = ", ".join([primary.shelter.name, *linked])
    return emit_event(
        _shift_program(primary), FeedEvent.Kind.DELIVERED,
        f"{family_display(family)} delivered {meals} meals to {places}",
        _date_label(primary.date),
        shift=primary, actor_family=family,
        actor_user=_actor_user_for_family(actor, family),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "linked_shelter_names": linked,
                 "total_meals": meals},
        dedupe_key=f"delivered:{primary.id}",
        occurred_at=occurred_at or run.delivered_at)


def emit_thank_you(shift, kind, actor=None, occurred_at=None):
    primary = _primary(shift)
    from . import services

    host = services.slot_family(primary, "cook")
    name = family_display(host) if host else "Our volunteers"
    if kind == FeedEvent.Kind.THANK_YOU_READY:
        headline = f"Thank-you post ready for {primary.shelter.name}"
        detail = f"{name} shared pictures and details for " \
                 f"{_date_label(primary.date)}."
        dedupe = f"thank_you_ready:{primary.id}"
    else:
        headline = f"Thank-you post shared for {primary.shelter.name}"
        detail = f"Thank you, {name}, for serving on " \
                 f"{_date_label(primary.date)}."
        dedupe = f"thank_you_posted:{primary.id}"
    photos = list(primary.photos.filter(
        consent_confirmed=True).order_by("created_at")[:8])
    return emit_event(
        _shift_program(primary), kind, headline, detail,
        shift=primary, actor_family=host,
        actor_user=_actor_user_for_family(actor, host),
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "linked_shelter_names": _linked_names(primary),
                 "total_meals": primary.host_meals_count
                 or _total_meals(primary)},
        dedupe_key=dedupe, photos=photos, occurred_at=occurred_at)


# --- access -----------------------------------------------------------

def feed_context(user, slug):
    """Resolve program + the caller's ACTUAL role in it.

    No default-program fallback: a signed-in user with no volunteer
    membership / coordinator / supervisor / admin role in this exact
    program gets the same 404 as a cross-program or unknown slug.
    """
    from apps.programs.access import user_blocked
    from apps.programs.models import Program
    from apps.programs.permissions import roles_for_program

    program = Program.objects.filter(
        slug=slug, is_active=True).first()
    if program is None:
        raise Http404("Program not found.")
    roles = roles_for_program(user, program)
    if not roles["roles"]:
        raise Http404("Program not found.")
    family = get_user_family(user)
    return {
        "program": program, "roles": roles,
        "is_organizer": bool(roles["is_organizer"]),
        "family": family,
        "blocked": user_blocked(program, user, family),
        "user": user,
    }


# --- cursor pagination -------------------------------------------------

def encode_cursor(moment, row_id):
    raw = json.dumps([moment.isoformat(), str(row_id)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(value):
    """(datetime, uuid) or ValueError for a malformed cursor."""
    try:
        padded = value + "=" * (-len(value) % 4)
        moment_raw, row_id = json.loads(
            base64.urlsafe_b64decode(padded.encode()))
        from django.utils.dateparse import parse_datetime

        moment = parse_datetime(str(moment_raw))
        if moment is None:
            raise ValueError("bad cursor")
        if timezone.is_naive(moment):
            moment = timezone.make_aware(moment, timezone.utc)
        return moment, uuid.UUID(str(row_id))
    except (ValueError, TypeError, binascii.Error, json.JSONDecodeError) \
            as exc:
        raise ValueError("Invalid cursor.") from exc


def parse_page_size(request, default=20, maximum=50):
    raw = request.query_params.get("page_size")
    if raw in (None, ""):
        return default
    try:
        size = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("page_size must be a whole number.") from exc
    if size < 1:
        raise ValueError("page_size must be at least 1.")
    return min(size, maximum)


def keyset_page(qs, cursor, page_size, field, descending=True):
    """One keyset page; returns (rows, next_cursor_or_None)."""
    from django.db.models import Q

    if cursor:
        moment, row_id = decode_cursor(cursor)
        if descending:
            qs = qs.filter(Q(**{f"{field}__lt": moment})
                           | Q(**{field: moment, "id__lt": row_id}))
        else:
            qs = qs.filter(Q(**{f"{field}__gt": moment})
                           | Q(**{field: moment, "id__gt": row_id}))
    order = (f"-{field}", "-id") if descending else (field, "id")
    rows = list(qs.order_by(*order)[:page_size + 1])
    next_cursor = None
    if len(rows) > page_size:
        rows = rows[:page_size]
        last = rows[-1]
        next_cursor = encode_cursor(getattr(last, field), last.id)
    return rows, next_cursor


# --- serialization ------------------------------------------------------

def _person_payload(user, family, fallback=""):
    name = family_display(family) if family else fallback
    return {"name": name, "family_name": family_display(family),
            "avatar_url": _avatar_url(user)}


def comment_payload(comment, ctx, organizer_cache=None):
    from apps.programs.permissions import roles_for_program

    author_id = comment.author_user_id
    if organizer_cache is not None and author_id in organizer_cache:
        is_organizer = organizer_cache[author_id]
    else:
        is_organizer = bool(roles_for_program(
            comment.author_user, ctx["program"])["is_organizer"])
        if organizer_cache is not None:
            organizer_cache[author_id] = is_organizer
    person = _person_payload(
        comment.author_user, comment.author_family,
        fallback="Organizer" if is_organizer else "Volunteer")
    return {
        "id": str(comment.id), "body": comment.body,
        "created_at": comment.created_at.isoformat(),
        "author": {**person, "is_organizer": is_organizer},
        "can_delete": bool(not ctx["blocked"] and (
            ctx["is_organizer"]
            or author_id == ctx["user"].id)),
    }


def _signup_payload(event):
    shift = event.shift
    if shift is None:
        return None
    linked = []
    prefetched = getattr(shift, "_prefetched_objects_cache", {}).get(
        "linked_shifts")
    if prefetched is not None:
        linked = sorted(prefetched, key=lambda g: g.shelter.name)
    elif shift.primary_shift_id:
        # Stored shift is normally the primary; a linked row (only
        # possible for shelter_unlinked before detach) reports itself.
        linked = []
    else:
        linked = list(shift.linked_shifts.select_related("shelter")
                      .order_by("shelter__name"))
    return {
        "shift_id": str(shift.id), "date": shift.date.isoformat(),
        "shelter_name": shift.shelter.name,
        "linked_shelter_names": [g.shelter.name for g in linked],
        "total_meals": shift.meals_needed
        + sum(g.meals_needed for g in linked),
    }


def _photos_payload(event):
    shift = event.shift
    grouped_ids = set()
    if shift is not None:
        grouped_ids = {shift.id}
        prefetched = getattr(shift, "_prefetched_objects_cache",
                             {}).get("linked_shifts")
        if prefetched is not None:
            grouped_ids |= {g.id for g in prefetched}
    photos = getattr(event, "_prefetched_objects_cache", {}).get(
        "photos")
    if photos is None:
        photos = list(event.photos.select_related(
            "shift__shelter__program", "party__program").all())
    out = []
    for photo in sorted(photos, key=lambda p: p.created_at):
        # Recheck consent and belonging on every read.
        if not photo.consent_confirmed:
            continue
        if photo.shift_id:
            if photo.shift.shelter.program_id != event.program_id:
                continue
            if shift is not None and photo.shift_id not in grouped_ids \
                    and photo.shift.primary_shift_id != shift.id:
                continue
        elif photo.party_id:
            party_program_id = photo.party.program_id or (
                photo.party.shift.shelter.program_id
                if photo.party.shift_id else None)
            if party_program_id != event.program_id:
                continue
        url = photo_public_url(photo)
        if url:
            out.append({"id": str(photo.id), "url": url})
        if len(out) >= 8:
            break
    return out


def event_payload(event, ctx, heart_count=None, comment_count=None,
                  hearted_by_me=None, hearts_preview=None,
                  comments_preview=None, organizer_cache=None):
    if heart_count is None:
        heart_count = event.hearts.count()
    if comment_count is None:
        comment_count = event.comments.filter(
            deleted_at__isnull=True).count()
    if hearted_by_me is None:
        hearted_by_me = event.hearts.filter(user=ctx["user"]).exists()
    if hearts_preview is None:
        hearts_preview = list(event.hearts.select_related(
            "user", "family").order_by("-created_at", "-id")[:5])
    if comments_preview is None:
        comments_preview = list(reversed(list(
            event.comments.filter(deleted_at__isnull=True)
            .select_related("author_user", "author_family")
            .order_by("-created_at", "-id")[:3])))
    actor_name = family_display(event.actor_family) or (
        (event.payload or {}).get("actor_label") or "")
    return {
        "id": str(event.id), "kind": event.kind,
        "headline": event.headline, "detail": event.detail,
        "created_at": event.created_at.isoformat(),
        "last_activity_at": event.last_activity_at.isoformat(),
        "actor": {
            "family_name": actor_name,
            "avatar_url": _avatar_url(event.actor_user)
            or _family_avatar_url(event.actor_family),
        },
        "signup": _signup_payload(event),
        "photos": _photos_payload(event),
        "heart_count": heart_count,
        "hearted_by_me": bool(hearted_by_me),
        "hearts_preview": [
            _person_payload(h.user, h.family, fallback="Volunteer")
            for h in hearts_preview],
        "comment_count": comment_count,
        "comments_preview": [
            comment_payload(c, ctx, organizer_cache)
            for c in comments_preview],
        "can_heart": not ctx["blocked"],
        "can_comment": not ctx["blocked"],
        "can_hide": bool(ctx["is_organizer"] and not ctx["blocked"]),
    }


def event_payloads(events, ctx):
    """Serialize a page with bulk counts/previews (no N+1 storms)."""
    from django.db.models import Count, Exists, OuterRef, Q

    if not events:
        return []
    ids = [e.id for e in events]
    annotated = {
        row.id: row for row in FeedEvent.objects.filter(id__in=ids)
        .annotate(
            _heart_count=Count("hearts", distinct=True),
            _comment_count=Count(
                "comments",
                filter=Q(comments__deleted_at__isnull=True),
                distinct=True),
            _hearted=Exists(FeedHeart.objects.filter(
                event_id=OuterRef("pk"), user=ctx["user"])))}
    from django.db.models import F, Window
    from django.db.models.functions import RowNumber

    hearts_by_event = {}
    ranked_hearts = FeedHeart.objects.filter(
        event_id__in=ids).annotate(
        _rn=Window(RowNumber(), partition_by=F("event_id"),
                   order_by=[F("created_at").desc(),
                             F("id").desc()]))
    for heart in (FeedHeart.objects.filter(
            pk__in=ranked_hearts.filter(_rn__lte=5).values("pk"))
            .select_related("user", "family")
            .order_by("-created_at", "-id")):
        hearts_by_event.setdefault(heart.event_id, []).append(heart)
    comments_by_event = {}
    ranked_comments = FeedComment.objects.filter(
        event_id__in=ids, deleted_at__isnull=True).annotate(
        _rn=Window(RowNumber(), partition_by=F("event_id"),
                   order_by=[F("created_at").desc(),
                             F("id").desc()]))
    for comment in (FeedComment.objects.filter(
            pk__in=ranked_comments.filter(_rn__lte=3).values("pk"))
            .select_related("author_user", "author_family")
            .order_by("-created_at", "-id")):
        comments_by_event.setdefault(
            comment.event_id, []).append(comment)
    organizer_cache = {}
    out = []
    for event in events:
        row = annotated.get(event.id)
        out.append(event_payload(
            event, ctx,
            heart_count=row._heart_count if row else 0,
            comment_count=row._comment_count if row else 0,
            hearted_by_me=row._hearted if row else False,
            hearts_preview=hearts_by_event.get(event.id, []),
            comments_preview=list(reversed(
                comments_by_event.get(event.id, []))),
            organizer_cache=organizer_cache))
    return out


def feed_queryset(program):
    from django.db.models import Prefetch

    return (FeedEvent.objects.filter(
        program=program, hidden_at__isnull=True)
        .select_related("shift__shelter", "actor_family", "actor_user")
        .prefetch_related(
            "shift__linked_shifts__shelter",
            "actor_family__members__user",
            Prefetch("photos", queryset=Photo.objects.select_related(
                "shift__shelter__program", "party__program"))))


# --- lazy backfill -------------------------------------------------------

BACKFILL_CAP = 200


def backfill_feed(program):
    """Seed recent safe activity on first feed fetch.

    Idempotent: only runs when the program has no feed events at
    all, and every card carries the same dedupe/coalesce key the
    live path would use, so a concurrent first fetch cannot double
    post. Capped; timestamps come from the source rows.
    """
    if feed_is_suppressed():
        return 0
    if FeedEvent.objects.filter(program=program).exists():
        return 0
    from .models import (
        DeliveryRun,
        JoinRequest,
        ShiftOffer,
        SupplyClaim,
    )

    today = timezone.localdate()
    candidates = []  # (occurred_at, callable)

    def add(occurred, fn):
        if occurred is not None:
            candidates.append((occurred, fn))

    # Recent/future primary Signups, bulk-grouped per shelter/day.
    shifts = list(Shift.objects.filter(
        shelter__program=program, primary_shift__isnull=True,
        date__gte=today - timedelta(days=60),
        date__lte=today + timedelta(days=180))
        .exclude(status=Shift.Status.CANCELLED)
        .select_related("shelter", "shelter__program")
        .order_by("-created_at")[:120])
    by_shelter_day = {}
    for shift in shifts:
        key = (shift.shelter_id, shift.created_at.date())
        by_shelter_day.setdefault(key, []).append(shift)
    for group in by_shelter_day.values():
        group.sort(key=lambda s: s.date)
        add(group[0].created_at,
            lambda group=group: emit_signup_created(
                group[0], shifts=group))

    # Accepted joins on primaries only (linked mirrors excluded).
    offers = (ShiftOffer.objects.filter(
        shift__shelter__program=program,
        shift__primary_shift__isnull=True,
        status__in=[ShiftOffer.Status.ACCEPTED,
                    ShiftOffer.Status.COMPLETED],
        shift__date__gte=today - timedelta(days=90))
        .exclude(family__is_demo=True)
        .select_related("shift__shelter__program", "family")
        .order_by("-responded_at", "-created_at")[:80])
    for offer in offers:
        occurred = offer.responded_at or offer.created_at
        add(occurred, lambda offer=offer, occurred=occurred:
            emit_joined(offer.shift, offer.family,
                        offer.accepted_role or offer.role,
                        occurred_at=occurred))

    joins = (JoinRequest.objects.filter(
        status=JoinRequest.Status.ACCEPTED,
        party__date__gte=today - timedelta(days=90))
        .filter(models_q_party_program(program))
        .exclude(family__is_demo=True)
        .select_related("party__program", "party__host_family",
                        "party__shift__shelter__program", "family")
        .order_by("-responded_at", "-created_at")[:40])
    for join in joins:
        add(join.responded_at or join.created_at,
            lambda join=join: emit_party_joined(join))

    # Menu / supplies / contributions currently open.
    open_shifts = [s for s in shifts
                   if s.date >= today - timedelta(days=30)]
    for shift in open_shifts[:60]:
        if shift.menu_mode == "in_app":
            names = [m.name for m in shift.menu_items.all()]
            add(shift.updated_at,
                lambda shift=shift, names=names: (
                    emit_menu(shift, before_names=[],
                              before_mode="unset",
                              occurred_at=shift.updated_at)
                    if names else emit_supplies_opened(
                        shift, occurred_at=shift.updated_at)))
        add(shift.updated_at,
            lambda shift=shift: maybe_emit_contributions_opened(
                shift, occurred_at=shift.updated_at))

    # Supply claims, grouped per Signup/family/status.
    claims = (SupplyClaim.objects.filter(
        shift__shelter__program=program,
        shift__primary_shift__isnull=True,
        status__in=[SupplyClaim.Status.CLAIMED,
                    SupplyClaim.Status.BROUGHT],
        shift__date__gte=today - timedelta(days=90))
        .exclude(family__is_demo=True)
        .select_related("shift__shelter__program", "family")
        .order_by("-created_at")[:120])
    claim_groups = {}
    for claim in claims:
        key = (claim.shift_id, claim.family_id, claim.status)
        claim_groups.setdefault(key, []).append(claim)
    for group in claim_groups.values():
        latest = max(
            (c.brought_at or c.created_at) for c in group)
        first = group[0]
        add(latest, lambda first=first, group=group, latest=latest:
            _emit_backfill_supply(first, len(group), latest))

    # Consented photos, grouped per Signup/uploader.
    photos = (Photo.objects.filter(
        consent_confirmed=True, shift__shelter__program=program,
        shift__primary_shift__isnull=True,
        shift__date__gte=today - timedelta(days=90))
        .select_related("shift__shelter__program", "uploaded_by")
        .order_by("-created_at")[:120])
    photo_groups = {}
    for photo in photos:
        key = (photo.shift_id, photo.uploaded_by_id)
        photo_groups.setdefault(key, []).append(photo)
    for group in photo_groups.values():
        latest = max(p.created_at for p in group)
        add(latest, lambda group=group, latest=latest:
            _emit_backfill_photos(program, group, latest))

    runs = (DeliveryRun.objects.filter(
        shift__shelter__program=program,
        status__in=[DeliveryRun.Status.DELIVERED,
                    DeliveryRun.Status.CONFIRMED],
        delivered_at__isnull=False)
        .exclude(family__is_demo=True)
        .select_related("shift__shelter__program", "family")
        .order_by("-delivered_at")[:40])
    for run in runs:
        add(run.delivered_at, lambda run=run: emit_delivered(run))

    lifecycle = [s for s in shifts if s.host_submitted_at
                 or s.posted_at]
    for shift in lifecycle[:60]:
        if shift.host_submitted_at:
            add(shift.host_submitted_at,
                lambda shift=shift: emit_thank_you(
                    shift, FeedEvent.Kind.THANK_YOU_READY,
                    occurred_at=shift.host_submitted_at))
        if shift.posted_at:
            add(shift.posted_at,
                lambda shift=shift: emit_thank_you(
                    shift, FeedEvent.Kind.THANK_YOU_POSTED,
                    occurred_at=shift.posted_at))

    candidates.sort(key=lambda item: item[0], reverse=True)
    created = 0
    for _occurred, fn in candidates[:BACKFILL_CAP]:
        try:
            if fn() is not None:
                created += 1
        except Exception:
            logger.exception("sewa feed backfill item failed")
    return created


def models_q_party_program(program):
    from django.db.models import Q

    return Q(party__program=program) | Q(
        party__program__isnull=True,
        party__shift__shelter__program=program)


def _emit_backfill_supply(claim, count, occurred):
    primary = _primary(claim.shift)
    contributed = claim.status == "brought"
    kind = FeedEvent.Kind.SUPPLY_CONTRIBUTED if contributed \
        else FeedEvent.Kind.SUPPLY_CLAIMED
    verb = "contributed supplies" if contributed else "claimed supplies"
    return emit_event(
        _shift_program(primary), kind,
        f"{family_display(claim.family)} {verb} for "
        f"{primary.shelter.name}",
        f"{{count}} supplies item(s) for {_date_label(primary.date)}.",
        shift=primary, actor_family=claim.family,
        payload={"date": primary.date.isoformat(),
                 "shelter_name": primary.shelter.name,
                 "total_meals": _total_meals(primary),
                 "count": count},
        coalesce_key=f"supply:{kind}:{primary.id}:{claim.family_id}",
        coalesce_window_hours=12, occurred_at=occurred)


def _emit_backfill_photos(program, group, occurred):
    first = group[0]
    actor_family = get_user_family(first.uploaded_by) \
        if first.uploaded_by_id else None
    if actor_family is not None and actor_family.is_demo:
        return None
    return emit_photos(
        first.shift, group, actor_family=actor_family,
        actor_user=first.uploaded_by, program=program,
        occurred_at=occurred)
