"""Host workspace: host plan, team invites, messages, wrap-up.

Host owns the event, organizer is the safety net (Kamal, Jan 1
2027). Privacy rings unchanged: pickup place/note, other cooking
location and payment handles are Ring 2 (team + organizers);
toggles, cap and counts are Ring 1 facts; named invite history
stays Ring 3.
"""
from django.utils import timezone
from rest_framework.serializers import TimeField

from apps.core.permissions import get_user_family, is_coordinator

from . import services
from .models import Shift

PLAN_FIELDS = (
    "cooking_location_type", "cooking_location_text", "pickup_time",
    "pickup_place", "pickup_note", "delivery_help_needed",
    "delivery_open", "contributors_open", "contributor_cap",
    "payment_scope", "signup_zelle_handle", "signup_venmo_handle",
    "signup_paypal_handle", "signup_payment_display_name",
)


def is_host(user, shift):
    fam = get_user_family(user)
    host = services.slot_family(services.primary_of(shift), "cook")
    return bool(fam and host and fam.id == host.id)


def can_edit_plan(user, shift):
    primary = services.primary_of(shift)
    return bool(is_host(user, primary) or is_coordinator(
        user, program=primary.shelter.program))


def host_plan_payload(user, shift):
    """Ring-scoped host plan. Ring 1: toggles/cap/counts/location
    kind/shelters+meals. Ring 2/3 adds pickup + payment scope."""
    primary = services.primary_of(shift)
    grouped = services.grouped_shifts(primary)
    team = bool(user and getattr(user, "is_authenticated", False)
                and (services.is_team_member(user, primary)
                     or is_coordinator(
                         user, program=primary.shelter.program)))
    host = services.slot_family(primary, "cook")
    scrubbed = bool(host is not None and host.is_demo and team is False)
    payload = {
        "cooking_location_type": primary.cooking_location_type,
        "delivery_help_needed": primary.delivery_help_needed,
        "delivery_open": primary.delivery_open,
        "contributors_open": primary.contributors_open,
        "contributor_cap": primary.contributor_cap,
        "contributor_count": services.contributor_count(primary),
        "contributors_full": bool(
            primary.contributor_cap is not None
            and services.contributor_count(primary)
            >= primary.contributor_cap),
        "shelters": [{
            "shift_id": str(g.id), "name": g.shelter.name,
            "meals_needed": g.meals_needed,
        } for g in grouped],
        "total_meals": sum(g.meals_needed for g in grouped),
        "handed_over": primary.handed_over_at is not None,
        "handed_over_at": (primary.handed_over_at.isoformat()
                           if primary.handed_over_at else None),
        "can_edit": can_edit_plan(user, primary) if user else False,
        # Ring 2 fields, null/empty for Ring 1.
        "cooking_location_text": (
            primary.cooking_location_text if team and not scrubbed
            else ""),
        "pickup_time": (
            primary.pickup_time.isoformat()
            if team and primary.pickup_time else None),
        "pickup_place": (
            primary.pickup_place if team and not scrubbed else ""),
        "pickup_note": (
            primary.pickup_note if team and not scrubbed else ""),
        "payment_scope": primary.payment_scope if team else None,
    }
    return payload


def _clean_text(value, limit=255):
    return str(value or "").strip()[:limit]


def update_host_plan(shift, actor, data):
    """Validate + save host plan; notify team on material change
    and organizers when a role is closed. Raises ValueError."""
    primary = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(
            pk=services.primary_of(shift).pk)
    if primary.status in (Shift.Status.COMPLETED,
                          Shift.Status.CANCELLED):
        raise ValueError("This Signup is closed.")
    before = {f: getattr(primary, f) for f in PLAN_FIELDS}
    updates = {}
    if "cooking_location_type" in data:
        value = data["cooking_location_type"]
        if value not in ("home", "other"):
            raise ValueError(
                "cooking_location_type must be home or other.")
        updates["cooking_location_type"] = value
    for field in ("cooking_location_text", "pickup_place",
                  "signup_zelle_handle", "signup_venmo_handle",
                  "signup_paypal_handle",
                  "signup_payment_display_name"):
        if field in data:
            updates[field] = _clean_text(data[field])
    if "pickup_note" in data:
        updates["pickup_note"] = _clean_text(data["pickup_note"], 1000)
    if "pickup_time" in data:
        raw = data["pickup_time"] or None
        try:
            updates["pickup_time"] = TimeField(
                allow_null=True).run_validation(raw)
        except Exception:
            raise ValueError("pickup_time must be HH:MM.") from None
    for field in ("delivery_help_needed", "delivery_open",
                  "contributors_open"):
        if field in data:
            if not isinstance(data[field], bool):
                raise ValueError(f"{field} must be true or false.")
            updates[field] = data[field]
    # Help not needed closes delivery to others; reopening help
    # reopens unless the host explicitly closed it in same save.
    if updates.get("delivery_help_needed") is False:
        updates.setdefault("delivery_open", False)
    if updates.get("delivery_help_needed") is True \
            and "delivery_open" not in data:
        updates["delivery_open"] = True
    if "contributor_cap" in data:
        cap = data["contributor_cap"]
        if cap is not None:
            if isinstance(cap, bool) or not isinstance(cap, int) \
                    or cap < 0 or cap > 50:
                raise ValueError(
                    "contributor_cap must be 0-50 or null.")
            if cap < services.contributor_count(primary):
                raise ValueError(
                    "Contributor cap is below the families already "
                    "contributing. Remove a contributor first "
                    "(ask an organizer).")
        updates["contributor_cap"] = cap
    if "payment_scope" in data:
        if data["payment_scope"] not in ("family_default",
                                         "signup_only"):
            raise ValueError(
                "payment_scope must be family_default or signup_only.")
        updates["payment_scope"] = data["payment_scope"]
    # Family-default handles are edited explicitly, never silently:
    # only when scope is family_default AND handles were sent.
    family_handles = {}
    scope = updates.get("payment_scope", primary.payment_scope)
    if scope == "family_default":
        for src, dst in (("zelle_handle", "zelle_handle"),
                         ("venmo_handle", "venmo_handle"),
                         ("paypal_handle", "paypal_handle"),
                         ("payment_display_name",
                          "payment_display_name")):
            if src in data:
                family_handles[dst] = _clean_text(data[src])
    for field, value in updates.items():
        setattr(primary, field, value)
    if updates:
        primary.save(update_fields=[*updates, "updated_at"])
    if family_handles:
        host = services.slot_family(primary, "cook")
        if host is not None:
            for field, value in family_handles.items():
                setattr(host, field, value)
            host.save(update_fields=[*family_handles, "updated_at"])
    changed = [f for f in updates if before[f] != updates[f]]
    if changed or family_handles:
        labels = {
            "cooking_location_type": "cooking location",
            "cooking_location_text": "cooking location",
            "pickup_time": "pickup time",
            "pickup_place": "pickup place",
            "pickup_note": "pickup note",
            "delivery_help_needed": "delivery help",
            "delivery_open": "delivery role",
            "contributors_open": "contributor joins",
            "contributor_cap": "contributor cap",
            "payment_scope": "payment details",
        }
        what = ", ".join(sorted({labels.get(f, "host plan")
                                 for f in changed})) or "payment details"
        log_activity(primary, actor, "host_plan",
                     f"Host plan changed: {what}.")
        services.notify_team_families(
            primary,
            f"Host plan update for {primary.shelter.name} on "
            f"{primary.date:%b %d}: {what} changed. Open the app "
            "for the current plan.",
            actor=actor, reference_type="shift_host_plan")
        closed = [f for f in ("delivery_open", "contributors_open")
                  if before[f] and updates.get(f) is False]
        if closed:
            services.notify_organizers(
                primary.shelter.program,
                f"The host closed "
                f"{' and '.join(c.replace('_open', '') for c in closed)} "
                f"joins for {primary.shelter.name} on "
                f"{primary.date:%b %d}.",
                actor=actor, shelters=[primary.shelter],
                reference_type="shift_host_plan",
                reference_id=primary.id,
                dedupe_prefix=f"host_plan_closed:{primary.id}:"
                              f"{','.join(closed)}:"
                              f"{timezone.localdate().isoformat()}")
    primary.refresh_from_db()
    return primary


def set_handed_over(shift, actor, handed_over=True):
    primary = services.primary_of(shift)
    if handed_over and primary.handed_over_at is None:
        primary.handed_over_at = timezone.now()
        primary.handed_over_by = actor
        primary.save(update_fields=[
            "handed_over_at", "handed_over_by", "updated_at"])
        log_activity(primary, actor, "handed_over",
                     "Food handed over for delivery.")
        services.notify_team_families(
            primary,
            f"Food handed over for {primary.shelter.name} on "
            f"{primary.date:%b %d}. Thank you!",
            actor=actor, reference_type="shift_handed_over",
            dedupe_prefix=f"handed_over:{primary.id}")
    elif not handed_over and primary.handed_over_at is not None:
        primary.handed_over_at = None
        primary.handed_over_by = None
        primary.save(update_fields=[
            "handed_over_at", "handed_over_by", "updated_at"])
    return primary


HOST_PENDING_INVITE_CAP = 10


def team_invite_state(user, shift):
    """Pending count only (Ring 1/2 fact). Named invite history,
    declines and expiry stay Ring 3 organizer-only."""
    from apps.core.test_families import show_test_data

    primary = services.primary_of(shift)
    pending = services.pending_invite_count(
        primary, include_test=show_test_data(user))
    host_pending = primary.offers.filter(
        status="offered", source="host").count()
    return {
        "shift_id": str(primary.id),
        "pending_invite_count": pending,
        "host_pending_invite_count": host_pending,
        "host_pending_invite_cap": HOST_PENDING_INVITE_CAP,
        "contributor_open": services.slot_open(primary, "contributor"),
        "delivery_open": services.slot_open(primary, "delivery"),
        "contributors_open": primary.contributors_open,
        "contributor_cap": primary.contributor_cap,
        "contributor_count": services.contributor_count(primary),
        "can_invite": can_edit_plan(user, primary),
    }


def invite_team_families(shift, actor, family_ids, role):
    """Host/organizer named invites for contributor or delivery.

    Respects the host plan (open toggles + contributor cap via
    slot_open), caps pending host invites, and reuses the shared
    eligibility gate (blocked/STOP-reachability, terminal invites
    never re-invited, membership). Test families are skipped
    unless the actor has debug test data ON. Nobody is added:
    an invite only becomes a role when the family accepts.
    Returns (created, skipped). Raises ValueError on bad input.
    """
    from apps.core.test_families import show_test_data
    from apps.families.models import Family

    from .models import ShiftOffer

    if role not in (ShiftOffer.Role.CONTRIBUTOR,
                    ShiftOffer.Role.DELIVERY):
        raise ValueError("role must be contributor or delivery.")
    if not isinstance(family_ids, list) or not family_ids:
        raise ValueError("family_ids must be a non-empty list.")
    primary = services.primary_of(shift)
    if primary.date < timezone.localdate():
        raise ValueError("That Signup has passed.")
    if not services.slot_open(primary, role):
        reason = services.role_closed_reason(primary, role)
        raise ValueError(reason or "That role is already filled.")
    host_pending = primary.offers.filter(
        status=ShiftOffer.Status.OFFERED,
        source=ShiftOffer.Source.HOST).count()
    room = HOST_PENDING_INVITE_CAP - host_pending
    if room <= 0:
        raise ValueError(
            f"{HOST_PENDING_INVITE_CAP} host invites are already "
            "pending for this Signup. Wait for replies first.")
    show_test = show_test_data(actor)
    families, skipped = [], []
    for family_id in family_ids[:room]:
        family = Family.objects.filter(
            pk=family_id, is_active=True).first()
        if family is None:
            skipped.append({"family_id": str(family_id),
                            "reason": "membership_not_active"})
        elif family.is_demo and not show_test:
            skipped.append({"family_id": str(family_id),
                            "reason": "test_family_hidden"})
        else:
            families.append(family)
    for family_id in family_ids[room:]:
        skipped.append({"family_id": str(family_id),
                        "reason": "host_invite_cap"})
    created, invite_skipped = services.invite_families(
        primary, families, source=ShiftOffer.Source.HOST,
        invited_by=actor, role=role)
    if created:
        log_activity(
            primary, actor, "team_invite",
            f"Invited {len(created)} "
            f"{'family' if len(created) == 1 else 'families'} "
            f"as {role}.")
    # Host sees counts and plain skip reasons, never declines.
    return created, skipped + invite_skipped


MESSAGE_TEAM_DAILY_LIMIT = 10
MESSAGE_TEAM_MAX_CHARS = 500


def can_message_team(user, shift):
    """Any team member (host/contributor/delivery) or organizer
    (Simplify 5, Kamal Jan 1 2027). Browsing volunteers cannot.
    Ring 2 only: never Feed, share, or WhatsApp free text."""
    primary = services.primary_of(shift)
    return bool(services.is_team_member(user, primary)
                or is_coordinator(
                    user, program=primary.shelter.program))


def log_activity(shift, actor, kind, summary):
    """Best-effort team-visible log entry (Ring 2)."""
    from .models import ShiftActivity

    try:
        return ShiftActivity.objects.create(
            shift=services.primary_of(shift), actor_user=actor,
            actor_family=get_user_family(actor) if actor else None,
            kind=kind, summary=summary[:500])
    except Exception:
        return None


def activity_payload(user, shift):
    """Team + organizers only. Caller checks permission.
    Message summaries are content-free; the text itself lives
    only in team inbox rows."""
    primary = services.primary_of(shift)
    rows = primary.activities.select_related(
        "actor_family").order_by("-created_at", "-id")[:50]
    fam = get_user_family(user)
    today_count = primary.activities.filter(
        kind="message_team", actor_family=fam,
        created_at__date=timezone.localdate()).count() if fam else 0
    return {
        "shift_id": str(primary.id),
        "activity": [{
            "id": str(r.id), "kind": r.kind,
            "summary": r.summary,
            "actor_family": (r.actor_family.name
                             if r.actor_family else None),
            "created_at": r.created_at.isoformat(),
        } for r in rows],
        "messages_sent_today": today_count,
        "messages_remaining_today": max(
            0, MESSAGE_TEAM_DAILY_LIMIT - today_count),
        "can_message_team": can_message_team(user, primary),
    }


def message_team(shift, actor, text):
    """Free-text team message: inbox + push to every team
    family, sender shown as family name. No WhatsApp free text
    (approved Utility templates cannot carry it). 500 chars,
    10/day per family per Signup. Returns sent count."""
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("Write a message first.")
    if len(text) > MESSAGE_TEAM_MAX_CHARS:
        raise ValueError(
            f"Keep it under {MESSAGE_TEAM_MAX_CHARS} characters.")
    primary = services.primary_of(shift)
    fam = get_user_family(actor)
    sent_today = primary.activities.filter(
        kind="message_team", actor_family=fam,
        created_at__date=timezone.localdate()).count() if fam else 0
    if sent_today >= MESSAGE_TEAM_DAILY_LIMIT:
        raise ValueError(
            f"Message team is limited to "
            f"{MESSAGE_TEAM_DAILY_LIMIT} a day per family for "
            "this Signup. Try again tomorrow.")
    sender = fam.name if fam else "Organizer"
    sent = services.notify_team_families(
        primary,
        f"{sender}: {text} "
        f"({primary.shelter.name}, {primary.date:%b %d})",
        actor=actor, reference_type="shift_message_team")
    # Organizers who are not on the team also see it in Messages.
    if not is_coordinator(actor, program=primary.shelter.program):
        services.notify_organizers(
            primary.shelter.program,
            f"{sender}: {text} "
            f"({primary.shelter.name}, {primary.date:%b %d})",
            actor=actor, shelters=[primary.shelter],
            reference_type="shift_message_team",
            reference_id=primary.id)
    log_activity(primary, actor, "message_team",
                 f"{sender} sent a team message.")
    return sent


def thank_you_preview(user, shift):
    """Host/organizer preview. Organizer still selects, edits
    and posts; host can only flag a pic for removal."""
    primary = services.primary_of(shift)
    state = services.thank_you_caption_state(primary)
    photos = [p for p in services.post_photo_payloads(
        primary, user=user) if p["selected"]]
    return {
        "shift_id": str(primary.id),
        "status": primary.status,
        "caption": state["caption"],
        "photos": photos,
        "organizer_posts": True,
        "can_flag_pic": is_host(user, primary),
        "note": "Preview only. An organizer reviews, edits and "
                "posts the thank-you. Flag a pic if it should "
                "not be used.",
    }


def flag_thank_you_pic(shift, actor, photo_id, reason=""):
    primary = services.primary_of(shift)
    photo = primary.photos.filter(pk=photo_id).first()
    if photo is None:
        raise ValueError("That pic is not on this Signup.")
    photo.flagged_for_removal_at = timezone.now()
    photo.flagged_for_removal_reason = _clean_text(reason)
    photo.save(update_fields=[
        "flagged_for_removal_at", "flagged_for_removal_reason",
        "updated_at"])
    log_activity(primary, actor, "thank_you_flag",
                 "Host flagged a thank-you pic for removal. "
                 "Organizer to decide.")
    services.notify_organizers(
        primary.shelter.program,
        f"The host flagged a thank-you pic for removal for "
        f"{primary.shelter.name} on {primary.date:%b %d}. "
        "Please review before posting.",
        actor=actor, shelters=[primary.shelter],
        reference_type="shift_thank_you_flag",
        reference_id=primary.id,
        dedupe_prefix=f"thank_you_flag:{photo.id}")
    return photo


# --- Organizer direct edits + people/shelters (Simplify 4,
# Kamal Jan 1 2027): no change requests. Host messages
# organizers outside the app; organizer opens the Signup and
# just does it. Every action notifies the team in plain words.

def organizer_edit_signup(shift, actor, data):
    """PATCH shifts/{id}/ organizer: {date?, meals_needed?,
    shelter_shift_id?}. Date moves the whole grouped Signup
    (conflict = plain ValueError); meals edits one shelter row.
    Pending invites follow a date move with notice."""
    from datetime import date as date_cls

    primary = services.primary_of(shift)
    if primary.status in (Shift.Status.COMPLETED,
                          Shift.Status.CANCELLED):
        raise ValueError("This Signup is closed.")
    grouped = services.grouped_shifts(primary)
    changes = []
    if data.get("date"):
        try:
            new_date = date_cls.fromisoformat(str(data["date"]))
        except ValueError:
            raise ValueError("date must be YYYY-MM-DD.") from None
        if new_date < timezone.localdate():
            raise ValueError("date cannot be in the past.")
        if new_date != primary.date:
            for g in grouped:
                if Shift.objects.filter(
                        shelter=g.shelter, date=new_date).exclude(
                        pk__in=[x.pk for x in grouped]).exclude(
                        status=Shift.Status.CANCELLED).exists():
                    raise ValueError(
                        f"{g.shelter.name} already has a Signup "
                        f"on {new_date}. Pick another date.")
            for g in grouped:
                g.date = new_date
                g.save(update_fields=["date", "updated_at"])
            changes.append(f"date is now {new_date:%b %d}")
    if data.get("meals_needed") is not None:
        meals = data["meals_needed"]
        if isinstance(meals, bool) or not isinstance(meals, int) \
                or not (1 <= meals <= 1000):
            raise ValueError("meals_needed must be 1-1000.")
        target = primary
        if data.get("shelter_shift_id"):
            target = next(
                (g for g in grouped
                 if str(g.id) == str(data["shelter_shift_id"])),
                None)
            if target is None:
                raise ValueError(
                    "That shelter is not on this Signup.")
        if meals != target.meals_needed:
            target.meals_needed = meals
            target.save(update_fields=["meals_needed",
                                       "updated_at"])
            changes.append(
                f"{target.shelter.name} is now {meals} meals")
    if not changes:
        raise ValueError("Nothing to change.")
    primary.refresh_from_db()
    log_activity(primary, actor, "organizer_edit",
                 "Organizer edited this Signup: "
                 + "; ".join(changes) + ".")
    services.notify_team_families(
        primary,
        f"Update for {primary.shelter.name}: "
        + "; ".join(changes) + ". Open the app for details.",
        actor=actor, reference_type="shift_organizer_edit")
    return primary


def organizer_add_shelter(shift, actor, shelter_id, meals=None):
    """Organizer adds any active shelter: reuse that day's
    unassigned Signup (pending invites cancelled by link), or
    create one; refuse plainly if it already has a host/team."""
    from apps.shelters.models import Shelter

    primary = services.primary_of(shift)
    shelter = Shelter.objects.filter(
        pk=shelter_id, program=primary.shelter.program,
        is_active=True).first() if shelter_id else None
    if shelter is None:
        raise ValueError("Pick an active shelter in this program.")
    if shelter.id in [g.shelter_id
                      for g in services.grouped_shifts(primary)]:
        raise ValueError(
            f"{shelter.name} is already on this Signup.")
    candidate = (Shift.objects.filter(
        shelter=shelter, date=primary.date)
        .exclude(status=Shift.Status.CANCELLED)
        .order_by("created_at").first())
    if candidate is not None and (
            services.slot_family(candidate, "cook") is not None
            or services.contributor_families(candidate)
            or candidate.primary_shift_id is not None):
        raise ValueError(
            f"{shelter.name} already has a family on "
            f"{primary.date:%b %d}. Open that Signup instead, "
            "or remove the shelter from it first.")
    if candidate is None:
        candidate = Shift.objects.create(
            shelter=shelter, date=primary.date,
            meals_needed=meals or shelter.meals_needed or 50)
    elif meals:
        candidate.meals_needed = meals
        candidate.save(update_fields=["meals_needed", "updated_at"])
    return services.link_shift(primary, candidate.id, actor=actor)


def organizer_cancel_signup(shift, actor, reason=""):
    """Soft-cancel the whole grouped Signup: history, pics and
    credit audit stay; offers/invites close; team notified.
    Hard delete stays for mistakes (DELETE shifts/{id}/)."""
    from .models import ReplacementRequest, ShiftOffer

    primary = services.primary_of(shift)
    if primary.status == Shift.Status.COMPLETED:
        raise ValueError("A completed Signup cannot be cancelled.")
    if primary.status == Shift.Status.CANCELLED:
        return primary
    grouped = services.grouped_shifts(primary)
    # Notify before closing offers so the team list is intact.
    services.notify_team_families(
        primary,
        f"The Signup for {primary.shelter.name} on "
        f"{primary.date:%b %d} has been cancelled by an "
        "organizer. Thank you for being willing to serve.",
        actor=actor, reference_type="shift_cancelled")
    now = timezone.now()
    ShiftOffer.objects.filter(
        shift__in=grouped,
        status__in=[ShiftOffer.Status.OFFERED,
                    ShiftOffer.Status.ACCEPTED]).update(
        status=ShiftOffer.Status.CANCELLED, responded_at=now,
        updated_at=now)
    ReplacementRequest.objects.filter(
        shift__in=grouped,
        status__in=[ReplacementRequest.Status.OPEN,
                    ReplacementRequest.Status.CLAIMED]).update(
        status=ReplacementRequest.Status.CANCELLED,
        updated_at=now)
    Shift.objects.filter(pk__in=[g.pk for g in grouped]).update(
        status=Shift.Status.CANCELLED, cancelled_at=now,
        cancellation_source="organizer", updated_at=now)
    primary.refresh_from_db()
    log_activity(primary, actor, "organizer_edit",
                 "Organizer cancelled this Signup."
                 + (f" {_clean_text(reason)}" if reason else ""))
    return primary


def remove_team_member(shift, actor, family_id, role):
    """People row remove: host removes contributor/delivery
    (never themselves/host); organizer removes anyone incl.
    host. Removed family is notified by unassign_slot."""
    from apps.families.models import Family

    primary = services.primary_of(shift)
    organizer = is_coordinator(
        actor, program=primary.shelter.program)
    host = is_host(actor, primary)
    if not organizer and not host:
        raise PermissionError(
            "Only the host family or an organizer can remove "
            "people from this Signup.")
    if role not in ("cook", "delivery", "contributor",
                    "cook_delivery"):
        raise ValueError("role must be cook, delivery or "
                         "contributor.")
    if host and not organizer and role in ("cook",
                                           "cook_delivery"):
        raise ValueError(
            "The host cannot remove the host. Ask for a "
            "substitute, or message an organizer.")
    family = Family.objects.filter(pk=family_id).first() \
        if family_id else None
    if family is None:
        raise ValueError("Pick a family on this Signup.")
    actor_family = get_user_family(actor)
    if actor_family and family.id == actor_family.id \
            and not organizer:
        raise ValueError("You cannot remove your own family.")
    affected = services.unassign_slot(
        primary, role, actor=actor, family_id=family.id)
    if not affected:
        raise ValueError("That family is not in that role on "
                         "this Signup.")
    log_activity(primary, actor, "organizer_edit",
                 f"{family.name} was removed as {role}.")
    return primary
