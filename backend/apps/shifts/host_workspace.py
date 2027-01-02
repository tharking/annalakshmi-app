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


MESSAGE_TEAM_PRESETS = {
    "menu_ready": "Menu is ready. Open the app to see the menu "
                  "and supplies list.",
    "pickup_changed": "Pickup plan changed. Open the app for "
                      "the current pickup time and place.",
    "supplies_needed": "Some supplies still need claiming. "
                       "Open the app to claim what you can bring.",
    "running_late": "Running a little late. Thank you for "
                    "your patience.",
    "thank_you": "Thank you, team, for serving together.",
}
MESSAGE_TEAM_DAILY_LIMIT = 3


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
    """Team + organizers only. Caller checks permission."""
    primary = services.primary_of(shift)
    rows = primary.activities.select_related(
        "actor_family").order_by("-created_at", "-id")[:50]
    today_count = primary.activities.filter(
        kind="message_team",
        created_at__date=timezone.localdate()).count()
    return {
        "shift_id": str(primary.id),
        "activity": [{
            "id": str(r.id), "kind": r.kind,
            "summary": r.summary,
            "actor_family": (r.actor_family.name
                             if r.actor_family else None),
            "created_at": r.created_at.isoformat(),
        } for r in rows],
        "message_presets": [
            {"key": k, "label": k.replace("_", " ").capitalize(),
             "text": v}
            for k, v in MESSAGE_TEAM_PRESETS.items()],
        "messages_sent_today": today_count,
        "messages_remaining_today": max(
            0, MESSAGE_TEAM_DAILY_LIMIT - today_count),
        "can_message_team": can_edit_plan(user, primary),
    }


def message_team(shift, actor, preset):
    """Preset update to the team: inbox + push (WhatsApp only
    via the approved Utility signup_update template when
    configured, never Marketing). Rate-limited per Signup.
    Returns sent count. Raises ValueError."""
    if preset not in MESSAGE_TEAM_PRESETS:
        raise ValueError(
            "preset must be one of "
            f"{sorted(MESSAGE_TEAM_PRESETS)}.")
    primary = services.primary_of(shift)
    sent_today = primary.activities.filter(
        kind="message_team",
        created_at__date=timezone.localdate()).count()
    if sent_today >= MESSAGE_TEAM_DAILY_LIMIT:
        raise ValueError(
            f"Message team is limited to "
            f"{MESSAGE_TEAM_DAILY_LIMIT} a day for this Signup. "
            "Try again tomorrow.")
    text = MESSAGE_TEAM_PRESETS[preset]
    sent = services.notify_team_families(
        primary,
        f"Team update for {primary.shelter.name} on "
        f"{primary.date:%b %d}: {text}",
        actor=actor, reference_type="shift_message_team")
    log_activity(primary, actor, "message_team",
                 f"Message to team: {text}")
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


def _change_request_row(req):
    return {
        "id": str(req.id), "kind": req.kind,
        "detail": req.detail,
        "proposed_date": (req.proposed_date.isoformat()
                          if req.proposed_date else None),
        "proposed_meals": req.proposed_meals,
        "target_family_id": (str(req.target_family_id)
                             if req.target_family_id else None),
        "target_family": (req.target_family.name
                          if req.target_family else None),
        "status": req.status, "applied": req.applied,
        "decision_note": req.decision_note,
        "created_at": req.created_at.isoformat(),
        "decided_at": (req.decided_at.isoformat()
                       if req.decided_at else None),
    }


def change_requests_payload(user, shift):
    primary = services.primary_of(shift)
    rows = primary.change_requests.select_related(
        "target_family").order_by("-created_at", "-id")[:50]
    return {
        "shift_id": str(primary.id),
        "change_requests": [_change_request_row(r) for r in rows],
        "can_request": is_host(user, primary),
        "can_decide": bool(is_coordinator(
            user, program=primary.shelter.program)),
    }


def create_change_request(shift, actor, data):
    from datetime import date as date_cls

    from apps.families.models import Family

    from .models import ShiftChangeRequest

    primary = services.primary_of(shift)
    kind = (data or {}).get("kind") or ""
    if kind not in ShiftChangeRequest.Kind.values:
        raise ValueError(
            "kind must be one of "
            f"{ShiftChangeRequest.Kind.values}.")
    if primary.change_requests.filter(
            kind=kind, status="pending").exists():
        raise ValueError(
            "A pending request of this kind already exists. "
            "Wait for the organizer decision.")
    proposed_date = None
    if kind == "date":
        try:
            proposed_date = date_cls.fromisoformat(
                str(data.get("proposed_date") or ""))
        except ValueError:
            raise ValueError(
                "proposed_date must be YYYY-MM-DD.") from None
        if proposed_date < timezone.localdate():
            raise ValueError("proposed_date cannot be in the past.")
    proposed_meals = None
    if kind == "meals":
        proposed_meals = data.get("proposed_meals")
        if isinstance(proposed_meals, bool) or not isinstance(
                proposed_meals, int) or not (
                1 <= proposed_meals <= 1000):
            raise ValueError("proposed_meals must be 1-1000.")
    target = None
    if kind == "remove_contributor":
        target = Family.objects.filter(
            pk=data.get("target_family_id")).first()
        if target is None or target.id not in {
                f.id for f in services.contributor_families(
                    primary)}:
            raise ValueError(
                "target_family_id must be a contributor family "
                "on this Signup.")
    req = ShiftChangeRequest.objects.create(
        shift=primary, requested_by=actor,
        requested_by_family=get_user_family(actor), kind=kind,
        detail=_clean_text(data.get("detail"), 1000),
        proposed_date=proposed_date,
        proposed_meals=proposed_meals, target_family=target)
    label = dict(ShiftChangeRequest.Kind.choices)[kind]
    log_activity(primary, actor, "change_request",
                 f"Host requested organizer change: {label}.")
    services.notify_organizers(
        primary.shelter.program,
        f"Host change request ({label}) for "
        f"{primary.shelter.name} on {primary.date:%b %d}. "
        "Open the Signup to approve or decline.",
        actor=actor, shelters=[primary.shelter],
        reference_type="shift_change_request",
        reference_id=req.id,
        dedupe_prefix=f"change_request:{req.id}")
    return req


def decide_change_request(shift, actor, request_id, decision,
                          note=""):
    """Organizer decides. Date/meals/remove-contributor apply
    on approval; cancel/shelters are recorded as approved and
    the organizer finishes with the existing cancel/unlink
    controls (no destructive auto-apply)."""
    from .models import Shift, ShiftChangeRequest

    primary = services.primary_of(shift)
    req = primary.change_requests.filter(pk=request_id).first()
    if req is None:
        raise ValueError("Change request not found.")
    if req.status != "pending":
        raise ValueError("That request was already decided.")
    if decision not in ("approve", "decline"):
        raise ValueError("decision must be approve or decline.")
    applied = False
    next_step = ""
    if decision == "approve":
        if req.kind == "date":
            grouped = services.grouped_shifts(primary)
            for g in grouped:
                if Shift.objects.filter(
                        shelter=g.shelter,
                        date=req.proposed_date).exclude(
                        pk__in=[x.pk for x in grouped]).exists():
                    raise ValueError(
                        f"{g.shelter.name} already has a Signup "
                        f"on {req.proposed_date}. Decline or pick "
                        "another date first.")
            for g in grouped:
                g.date = req.proposed_date
                g.save(update_fields=["date", "updated_at"])
            applied = True
        elif req.kind == "meals":
            primary.meals_needed = req.proposed_meals
            primary.save(update_fields=["meals_needed",
                                        "updated_at"])
            applied = True
        elif req.kind == "remove_contributor":
            affected = services.unassign_slot(
                primary, "contributor", actor=actor,
                family_id=req.target_family_id)
            applied = bool(affected)
            if not applied:
                raise ValueError(
                    "That contributor is no longer on this Signup.")
        elif req.kind == "cancel":
            next_step = ("Approved. Use the organizer cancel "
                         "controls to cancel this Signup.")
        elif req.kind == "shelters":
            next_step = ("Approved. Use the shelter unlink/add "
                         "controls to finish this change.")
    req.status = ("approved" if decision == "approve"
                  else "declined")
    req.decided_by = actor
    req.decided_at = timezone.now()
    req.decision_note = _clean_text(note, 1000)
    req.applied = applied
    req.save(update_fields=[
        "status", "decided_by", "decided_at", "decision_note",
        "applied", "updated_at"])
    label = dict(ShiftChangeRequest.Kind.choices)[req.kind]
    log_activity(
        primary, actor, "change_request",
        f"Organizer {req.status} host change request: {label}."
        + (" Applied." if applied else ""))
    host = services.slot_family(primary, "cook")
    if host is not None:
        services.notify_family(
            host,
            f"Your change request ({label}) for "
            f"{primary.shelter.name} was {req.status}."
            + (f" {next_step}" if next_step else "")
            + " Open the app for details.",
            program=primary.shelter.program,
            reference_id=req.id, shift=primary,
            dedupe_key=f"change_request_decided:{req.id}")
    payload = _change_request_row(req)
    payload["next_step"] = next_step
    return payload
