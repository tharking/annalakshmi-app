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
