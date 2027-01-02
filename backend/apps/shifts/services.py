"""Invite engine, shift generation, offers/alternates, reminders.

Phase 2 (Kamal, Dec 26 2026): one invite engine, three triggers
(manual, organizer, shelter-driven daily auto). Auto tops future
no-host Signups up to 3 pending invites from auto-ON families,
inactive first. Anti-nagging guards (Kamal, Dec 29 2026, auto
invites only; organizer invites and self-signup unrestricted):
upcoming host/delivery within 30 days (contributor 21), served
within 30 days, any pending invite, max 1 auto invite per 30 days,
decline/skip cooldown 30 days, no-reply cooldown 45 days. A Signup
<=7 days away may relax recent-service and the frequency cap only
(never upcoming/pending/cooldowns), stamped in the Signup notes.
When auto still cannot reach 3 pending because the pool is
exhausted, organizers get one shortfall alert per shelter cluster
per threshold (T-21/T-7/T-2) with reason counts. Invites expire in
3 days with reminders on day 1 and day 2; decline/skip/expiry/
cancel is terminal for that family + Signup (never re-invited).
"""
import logging
import math
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.communications.providers import (
    button_payload,
    first_name,
    send_whatsapp,
)
from apps.core.validation import MAX_MEALS_DELIVERED
from apps.families.models import Family

from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    Photo,
    ReplacementRequest,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
    SupplyClaim,
)

logger = logging.getLogger(__name__)

# Invite engine constants (fixed by spec, not organizer knobs).
AUTO_PENDING_TARGET = 3
AUTO_CANCEL_GRACE_DAYS = 7
AUTO_COMPLETE_AFTER_DAYS = 1  # auto-close the day after service
INVITE_EXPIRY_DAYS = 3
INVITE_REMINDER_DAYS = (1, 2)
# Anti-nagging guards for auto invites (Kamal, Dec 29 2026).
AUTO_UPCOMING_HOST_DELIVERY_DAYS = 30
AUTO_UPCOMING_CONTRIBUTOR_DAYS = 21
AUTO_RECENT_SERVICE_DAYS = 30
AUTO_FREQUENCY_DAYS = 30  # max 1 auto invite per family per 30d
AUTO_DECLINE_COOLDOWN_DAYS = 30
AUTO_NO_REPLY_COOLDOWN_DAYS = 45
AUTO_URGENCY_DAYS = 7
AUTO_SHORTFALL_THRESHOLDS = (21, 7, 2)
# Reasons the <=7-day urgency escape may relax. Upcoming, pending
# and decline/no-reply cooldowns are never relaxed.
AUTO_URGENCY_RELAXABLE_REASONS = ("recent_service",
                                  "auto_frequency_cap")


def auto_scheduling_config(program, family=None):
    """The only remaining auto setting: the program kill switch.
    Gap/cap/wait/cadence knobs and family overrides were deleted in
    Phase 2; expiry is fixed at 3 days, reminders day 1 and day 2."""
    return {"program_enabled": bool(
        program is None or program.auto_scheduling_enabled)}


_UNSET = object()


def last_successful_cooking_party_dates(program, family_ids, today=None):
    """{family_id: date} of each family's last successful cooking
    party in this program, on/before today.

    Successful means completed service/party evidence, not merely a
    future signup: a verified cooking service record (cook+delivery,
    hosted/joined cooking party, or an imported past meal), a
    completed cooking party the family hosted or was accepted into,
    or a past Signup the family cooked for that reached the
    confirmed/waiting-for-pics/ready/completed stage. Delivery-only
    service is not a cooking party. Future-dated records
    (a party-join record is written when the join is accepted,
    before the party) never count until their date arrives.
    """
    today = today or timezone.localdate()
    family_ids = list(dict.fromkeys(family_ids or []))
    result = {}
    if program is None or not family_ids:
        return result

    def note(family_id, when):
        if when is not None and when <= today and (
                family_id not in result or when > result[family_id]):
            result[family_id] = when

    records = list(ServiceRecord.objects.filter(
        family_id__in=family_ids, verified=True,
        service_date__lte=today,
        kind__in=[ServiceRecord.Kind.COOK_DELIVERY,
                  ServiceRecord.Kind.COOKING_PARTY_HOST,
                  ServiceRecord.Kind.COOKING_PARTY_JOIN,
                  ServiceRecord.Kind.IMPORTED],
    ).filter(
        Q(shelter__program=program) | Q(party__program=program)
        | Q(shift__shelter__program=program)
    ).values("family_id", "service_date", "kind", "shift_id",
             "party__status"))
    # A cook_delivery record is also written for a delivery-only
    # family; that family did not cook, so it does not count.
    shift_ids = [r["shift_id"] for r in records if r["shift_id"]]
    delivery_only = set()
    if shift_ids:
        delivery_only = set(ShiftOffer.objects.filter(
            family_id__in=family_ids, shift_id__in=shift_ids,
            role=ShiftOffer.Role.DELIVERY,
            status__in=[ShiftOffer.Status.ACCEPTED,
                        ShiftOffer.Status.COMPLETED],
        ).values_list("family_id", "shift_id"))
    for record in records:
        if record["party__status"] == CookingParty.Status.CANCELLED:
            continue
        if (record["family_id"], record["shift_id"]) in delivery_only:
            continue
        note(record["family_id"], record["service_date"])

    parties = CookingParty.objects.filter(
        status=CookingParty.Status.COMPLETED, date__lte=today,
    ).filter(Q(program=program)
             | Q(shift__shelter__program=program))
    for family_id, when in parties.filter(
            host_family_id__in=family_ids).values_list(
                "host_family_id", "date"):
        note(family_id, when)
    for family_id, when in parties.filter(
            join_requests__family_id__in=family_ids,
            join_requests__status=JoinRequest.Status.ACCEPTED,
    ).values_list("join_requests__family_id", "date"):
        note(family_id, when)

    for family_id, when in ShiftOffer.objects.filter(
            family_id__in=family_ids,
            status__in=[ShiftOffer.Status.ACCEPTED,
                        ShiftOffer.Status.COMPLETED],
            role__in=[ShiftOffer.Role.COOK,
                      ShiftOffer.Role.COOK_DELIVERY],
            shift__shelter__program=program,
            shift__date__lte=today,
            shift__status__in=[Shift.Status.ASSIGNED,
                               Shift.Status.WAITING_FOR_PICS,
                               Shift.Status.READY_FOR_POST,
                               Shift.Status.COMPLETED],
    ).values_list("family_id", "shift__date"):
        note(family_id, when)
    return result


def last_successful_cooking_party_date(program, family, today=None):
    if program is None or family is None:
        return None
    return last_successful_cooking_party_dates(
        program, [family.id], today=today).get(family.id)


def auto_scheduling_eligible_from_date(last_cooking_party_date,
                                       gap_days=None):
    """Kept returning None so old clients reading eligible_from
    see no wait; anti-nagging guards live in invite eligibility,
    not in this legacy date field."""
    return None


def auto_scheduling_eligibility(program, family, today=None,
                                last_date=_UNSET):
    """Last-service dates for organizer/volunteer APIs.
    is_eligible stays True and eligible_from null for old OTA
    clients; whether an auto invite may go out today is decided
    by invite_ineligibility_reason's anti-nagging guards."""
    today = today or timezone.localdate()
    if last_date is _UNSET:
        last_date = last_successful_cooking_party_date(
            program, family, today=today)
    last_iso = last_date.isoformat() if last_date else None
    return {
        "last_successful_cooking_party_date": last_iso,
        "last_cooking_party_date": last_iso,
        "last_successful_service_date": last_iso,
        "auto_scheduling_eligible_from": None,
        "eligible_from": None,
        "eligibility_date": None,
        "is_eligible": True,
        "auto_scheduling_is_eligible": True,
    }


def mapped_shelters_for_family(program, family):
    """Active shelters the family is mapped to in this program
    (its nearby set). There is no main shelter; auto-scheduling
    needs at least one mapped shelter and offers across all."""
    from apps.shelters.nearby import mapped_shelters

    return mapped_shelters(program, family)


def offered_sunday_payload(offer):
    if offer is None:
        return None
    shift = offer.shift
    return {
        "offer_id": str(offer.id),
        "shift_id": str(shift.id),
        "date": shift.date.isoformat(),
        "start_time": (shift.start_time.isoformat()
                       if shift.start_time else None),
        "shelter_id": str(shift.shelter_id),
        "shelter_name": shift.shelter.name,
        "status": offer.status,
        "role": offer.role,
    }


def pending_offer_for_family(program, family, today=None):
    """Earliest live (offered, not yet answered) future Signup."""
    if program is None or family is None:
        return None
    today = today or timezone.localdate()
    return (ShiftOffer.objects.filter(
        family=family, status=ShiftOffer.Status.OFFERED,
        shift__shelter__program=program, shift__date__gte=today)
        .select_related("shift", "shift__shelter")
        .order_by("shift__date", "offered_at").first())


def auto_scheduling_payload(program, family, today=None, last_date=_UNSET,
                            offered_offer=_UNSET):
    """One auto-scheduling shape for organizer and volunteer APIs:
    mode, mapped shelters (the family's nearby set; there is no
    main shelter), currently offered Signup, pending family
    request, and the last-service date (no eligibility wait). The
    family or an organizer changes the mode and picks a nearby
    shelter, which maps the family to its 10-mile neighbors too.
    main_shelter_id/name/main_shelter stay one release as
    deprecated nulls for old clients."""
    today = today or timezone.localdate()
    mapped = mapped_shelters_for_family(program, family)
    if offered_offer is _UNSET:
        offered_offer = pending_offer_for_family(program, family, today)
    opted_out = False
    requested_at = None
    if program is not None and family is not None:
        from apps.communications.optin import get_opt_in, is_manual_only

        opted_out = is_manual_only(program, family)
        record = get_opt_in(program, family)
        if record is not None:
            requested_at = record.auto_scheduling_requested_at
    offered = offered_sunday_payload(offered_offer)
    payload = {
        "scheduling_mode": "manual_only" if opted_out else "auto",
        "auto_scheduling_enabled": not opted_out,
        "auto_scheduling_opted_out": opted_out,
        "auto_scheduling_requested": bool(requested_at and opted_out),
        "auto_scheduling_requested_at": (
            requested_at.isoformat() if requested_at else None),
        "mapped_shelter_ids": [str(s.id) for s in mapped],
        "mapped_shelter_names": [s.name for s in mapped],
        # Deprecated, one release: always null now.
        "main_shelter_id": None,
        "main_shelter_name": None,
        "main_shelter": None,
        "offered_sunday": offered,
        "next_offered_sunday": offered,
    }
    payload.update(auto_scheduling_eligibility(
        program, family, today=today, last_date=last_date))
    config = auto_scheduling_config(program, family)
    payload["config"] = config
    payload["program_auto_scheduling_enabled"] = config["program_enabled"]
    return payload


def _family_stats(family_ids, today):
    since = today - timedelta(days=365)
    rows = (ServiceRecord.objects.filter(
                family_id__in=family_ids, verified=True,
                service_date__lte=today)
            .values("family_id")
            .annotate(last_served=Max("service_date"),
                      services_12m=Count(
                          "id", filter=Q(service_date__gte=since))))
    return {r["family_id"]: r for r in rows}


def inactive_tier(days_since_last_signup):
    """Auto ranking tier, inactive first: 1 = never served or
    >180 days, 2 = 91-180, 3 = 31-90, 4 = served within the
    30-day recent-service guard (urgency relax / organizer
    suggestions only)."""
    if days_since_last_signup is None or days_since_last_signup > 180:
        return 1
    if days_since_last_signup > 90:
        return 2
    if days_since_last_signup > AUTO_RECENT_SERVICE_DAYS:
        return 3
    return 4


def signup_invite_elapsed_service_phrase(program, family, today=None):
    """Meta signup_invite {{5}}: elapsed time since last service.

    Uses verified program service records, with completed cooking
    evidence as a fallback. Months are capped at 12; unavailable
    history gets a neutral required value, never a blank variable.
    """
    today = today or timezone.localdate()
    if program is None or family is None:
        return "No recent service is recorded on your account."
    last = (ServiceRecord.objects.filter(
        family=family, verified=True, service_date__lte=today)
        .filter(Q(shelter__program=program)
                | Q(party__program=program)
                | Q(shift__shelter__program=program))
        .aggregate(last=Max("service_date"))["last"])
    cooking_last = last_successful_cooking_party_date(
        program, family, today=today)
    if cooking_last and (last is None or cooking_last > last):
        last = cooking_last
    if last is None or last > today:
        return "No recent service is recorded on your account."
    days = (today - last).days
    if days == 0:
        return "It has been 0 days since your last service."
    if days == 1:
        return "It has been 1 day since your last service."
    if days < 30:
        return f"It has been {days} days since your last service."
    months = days // 30
    if months >= 12:
        return ("You have not volunteered in 12+ months, which is "
                f"{days} days since your last service.")
    unit = "month" if months == 1 else "months"
    return (f"You have not volunteered in {months} {unit}, which is "
            f"{days} days since your last service.")


def rank_families(shelter=None, today=None, families=None):
    """Inactive-first family order: tier (never/>180d, 91-180d,
    31-90d, <=30d), then days since last Signup descending,
    tie-break fewer services in 12 months, mapped here, then name.
    Anti-nagging guards are applied by invite eligibility, not
    ranking. Mapped-ineligible families for this shelter are
    excluded. Returns [{family, score, reasons,
    services_last_12m, last_served, days_since_last_signup,
    inactive_tier, manual_only, mapped_here}] best-first; score is
    days since last Signup (9999 when never) for legacy callers."""
    today = today or timezone.localdate()
    qs = families if families is not None else Family.objects.filter(is_active=True)
    if shelter is not None and families is None:
        from apps.programs.models import ProgramMembership

        here = set(ProgramMembership.objects.filter(
            program=shelter.program, status=ProgramMembership.Status.ACTIVE)
            .values_list("family_id", flat=True))
        qs = qs.filter(pk__in=here)
    families = list(qs)
    mappings = {}
    if shelter is not None:
        from apps.shelters.models import ShelterVolunteer

        mappings = {m.family_id: m for m in ShelterVolunteer.objects.filter(
            shelter=shelter, is_active=True)}
        families = [f for f in families
                    if not (f.id in mappings and not mappings[f.id].eligible)]
    stats = _family_stats([f.id for f in families], today)
    last_cooking = (last_successful_cooking_party_dates(
        shelter.program, [f.id for f in families], today=today)
        if shelter is not None else {})
    ranked = []
    for fam in families:
        st = stats.get(fam.id, {})
        services = st.get("services_12m") or 0
        last = st.get("last_served")
        days_since = (today - last).days if last else None
        reasons = ["never served" if not last
                   else f"last served {days_since} day(s) ago",
                   f"{services} service(s) in last 12 months"]
        manual_only = False
        if shelter is not None:
            from apps.communications.optin import is_manual_only

            manual_only = is_manual_only(shelter.program, fam)
            if manual_only:
                reasons.append("volunteer invitations off: organizer invite "
                               "or manual signup only")
        mapping = mappings.get(fam.id) if shelter is not None else None
        ranked.append({
            "family": fam,
            "score": days_since if days_since is not None else 9999,
            "reasons": reasons,
            "services_last_12m": services,
            "last_served": last,
            "days_since_last_signup": days_since,
            "never_served": last is None,
            "inactive_tier": inactive_tier(days_since),
            "manual_only": manual_only,
            "last_successful_cooking_party_date": last_cooking.get(fam.id),
            "auto_scheduling_eligible_from": None,
            "mapped_here": bool(mapping and mapping.eligible),
        })
    return sorted(ranked, key=lambda r: (
        r["inactive_tier"],
        -(r["days_since_last_signup"]
          if r["days_since_last_signup"] is not None else 9999),
        r["services_last_12m"],
        0 if r["mapped_here"] else 1,
        r["family"].name))


def next_sundays(start, count):
    """The next `count` Signups on/after start (start itself if it is Signup)."""
    offset = (6 - start.weekday()) % 7  # Monday=0 ... Sunday=6
    first = start + timedelta(days=offset)
    return [first + timedelta(weeks=i) for i in range(count)]


def generate_shifts(shelter, weeks=12, start=None):
    """Create missing signups for a shelter. Idempotent.

    Once a closed shelter is open again, the signups its closure
    cancelled come back empty. Any other cancelled signup stays
    cancelled."""
    start = start or timezone.localdate()
    created = []
    for sunday in next_sundays(start, weeks):
        shift, was_created = Shift.objects.get_or_create(
            shelter=shelter, date=sunday,
            defaults={"meals_needed": shelter.meals_needed})
        if not was_created and shelter.is_active \
                and shift.cancel_reason == Shift.CancelReason.SHELTER_CLOSED:
            was_created = reopen_cancelled_signup(shift)
        if was_created:
            created.append(shift)
    return created


@transaction.atomic
def reopen_cancelled_signup(shift):
    """Put an upcoming cancelled signup back to open with no team.

    The old team was told it is cancelled, so nothing of theirs
    carries over: they sign up again like anyone else. Date, time
    and meals stay. Returns False when there is nothing to reopen.
    """
    locked = Shift.objects.select_for_update().get(pk=shift.pk)
    if (locked.status != Shift.Status.CANCELLED
            or locked.date < timezone.localdate()):
        return False
    now = timezone.now()
    # A new delivery family reuses the signup's run, so a cancelled
    # one left here would keep their delivery cancelled too.
    DeliveryRun.objects.filter(
        shift=locked, status=DeliveryRun.Status.CANCELLED).delete()
    locked.replacement_requests.filter(status__in=[
        ReplacementRequest.Status.OPEN,
        ReplacementRequest.Status.CLAIMED]).update(
        status=ReplacementRequest.Status.CANCELLED, updated_at=now)
    locked.supply_claims.filter(
        status=SupplyClaim.Status.CLAIMED).update(
        status=SupplyClaim.Status.RELEASED, released_at=now,
        updated_at=now)
    locked.menu_items.clear()
    _clear_host_details(locked)
    locked.menu_mode = Shift.MenuMode.UNSET
    locked.menu_text = ""
    locked.supply_checks, locked.supply_list = {}, []
    locked.status = Shift.Status.OPEN
    locked.cancel_reason = ""
    locked.cancelled_at = None
    locked.cancellation_source = ""
    # The closure line is for organizers; an open signup's notes are
    # read by volunteers.
    locked.notes = "\n".join(
        line for line in locked.notes.splitlines()
        if not CLOSURE_NOTE.match(line))
    locked.save()
    shift.refresh_from_db()
    return True


def fix_non_sunday_shifts(shelters, today=None):
    """Move future non-signups to the following Signup. Idempotent.

    Service day is Signup. Demo/staging data seeded with a wrong
    weekday (e.g. Saturday) is corrected in place so offers,
    applications and parties keep pointing at the same shift. If the
    target Signup already has a shift for that shelter, the stray is
    deleted only when nothing references it; otherwise it is left
    alone and reported as skipped. Past shifts are history and are
    never touched.
    """
    today = today or timezone.localdate()
    moved, deleted, skipped = 0, 0, 0
    strays = (Shift.objects.filter(shelter__in=shelters, date__gte=today)
              .exclude(status=Shift.Status.CANCELLED)
              .order_by("date"))
    for shift in strays:
        if shift.date.weekday() == 6:  # Sunday
            continue
        target = shift.date + timedelta(days=(6 - shift.date.weekday()) % 7)
        clash = Shift.objects.filter(
            shelter=shift.shelter, date=target).exclude(pk=shift.pk).exists()
        if not clash:
            shift.date = target
            shift.save(update_fields=["date", "updated_at"])
            # Keep a linked cooking party on the same day.
            shift.parties.filter(date__lt=target).update(date=target)
            moved += 1
        elif (not shift.offers.exists()
              and not shift.applications.exists()
              and not shift.parties.exists()
              and not hasattr(shift, "delivery_run")):
            shift.delete()
            deleted += 1
        else:
            skipped += 1
    return {"moved": moved, "deleted": deleted, "skipped": skipped}


def offer_shift_to_next_family(shift, exclude_family_ids=()):
    offer, _report = offer_shift_with_report(shift, exclude_family_ids)
    return offer


def offer_shift_with_report(shift, exclude_family_ids=()):
    """Auto-invite the stalest eligible auto-ON family to this
    Signup (one of the top-up-to-3 pending invites) and report who
    was invited / skipped and why. Kept for the generate-signups
    organizer action; the daily cron tops up to 3."""
    from apps.core.utils import display_name

    primary = primary_of(shift)
    report = {
        "shelter_name": primary.shelter.name,
        "date": primary.date.isoformat(),
        "offered": None,
        "skipped": [],
        "skipped_counts": {},
    }
    intent, invite_role = auto_invite_intent(primary)
    if intent is None:
        report["skipped_counts"]["host_and_delivery_filled"] = 1
        return None, report
    report["open_role_intent"] = intent
    if pending_invite_count(primary) >= AUTO_PENDING_TARGET:
        report["skipped_counts"]["pending_cap_reached"] = 1
        return None, report
    candidates = [c for c in _auto_candidates(
                      primary, timezone.localdate(), 1)
                  if c["family"].id not in exclude_family_ids]
    if candidates:
        # Name mapped families passed over for the stalest invitee.
        chosen_id = candidates[0]["family"].id
        for row in rank_families(shelter=primary.shelter):
            fam = row["family"]
            if fam.id == chosen_id or fam.id in exclude_family_ids:
                continue
            reason = invite_ineligibility_reason(primary, fam, auto=True)
            if reason:
                report["skipped_counts"][reason] = \
                    report["skipped_counts"].get(reason, 0) + 1
                if row.get("mapped_here"):
                    report["skipped"].append({
                        "family_name": display_name(fam.name),
                        "reason": reason, "reason_label": reason,
                        "mapped_here": True})
    if not candidates:
        # Name why the stalest families were passed over.
        for row in rank_families(shelter=primary.shelter)[:20]:
            fam = row["family"]
            if fam.id in exclude_family_ids:
                continue
            reason = invite_ineligibility_reason(primary, fam, auto=True)
            if reason:
                report["skipped_counts"][reason] = \
                    report["skipped_counts"].get(reason, 0) + 1
                if row.get("mapped_here"):
                    report["skipped"].append({
                        "family_name": display_name(fam.name),
                        "reason": reason, "reason_label": reason,
                        "mapped_here": True})
        return None, report
    created, _skipped = invite_families(
        primary, [candidates[0]["family"]],
        source=ShiftOffer.Source.AUTO, role=invite_role,
        urgency_relax_family_ids=(
            [candidates[0]["family"].id]
            if candidates[0]["urgency_relaxed"] else ()))
    if not created:
        return None, report
    from apps.shelters.models import ShelterVolunteer

    report["offered"] = {
        "family_name": display_name(created[0].family.name),
        "mapped_here": ShelterVolunteer.objects.filter(
            shelter=primary.shelter, family=created[0].family,
            is_active=True, eligible=True).exists(),
    }
    return created[0], report


@transaction.atomic
def offer_next_open_sunday_to_family(program, family,
                                     actor=None, today=None):
    """When auto-scheduling is switched on for a family, invite it
    to the earliest future no-host Signup across ALL its mapped
    shelters that still has pending-invite room (top-up-to-3),
    subject to the anti-nagging guards (strict here: the urgency
    escape belongs to the pool top-up, not to switching auto on).
    Returns {offer,
    created, reason, eligibility...}; reason is
    "no_mapped_shelter" when the family has no mapped shelter.
    """
    today = today or timezone.localdate()
    eligibility = auto_scheduling_eligibility(program, family, today=today)
    result = {"offer": None, "created": False, "reason": "",
              **eligibility}

    def done(reason, offer=None, created=False):
        result.update(reason=reason, offer=offer, created=created)
        return result

    if not program.auto_scheduling_enabled:
        return done("program_auto_scheduling_off")
    # Family-level reasons first, so the organizer hears
    # blocked/opted-out/unknown even when no Signup is open.
    from apps.communications.optin import (
        adult_contact,
        can_send_business_message,
        is_auto_scheduling_enabled,
    )
    from apps.programs.access import family_blocked
    from apps.programs.models import ProgramMembership

    if family_blocked(program, family):
        return done("number_blocked")
    if not ProgramMembership.objects.filter(
            program=program, family=family,
            status=ProgramMembership.Status.ACTIVE).exists():
        return done("membership_not_active")
    if not is_auto_scheduling_enabled(program, family):
        return done("auto_scheduling_off")
    member, minor_only = adult_contact(family)
    if member is None:
        return done("minor_no_adult_contact" if minor_only
                    else "no_adult_contact")
    allowed, wa_reason, _record = can_send_business_message(
        program, family, phone=member.phone)
    if not allowed and not family.members.filter(
            user__isnull=False).exists():
        return done({"opt_in_unknown": "unknown",
                     "opted_out": "opted_out"}.get(
                         wa_reason, wa_reason))
    mapped = mapped_shelters_for_family(program, family)
    if not mapped:
        return done("no_mapped_shelter")
    existing = (ShiftOffer.objects.filter(
        family=family, source=ShiftOffer.Source.AUTO,
        status=ShiftOffer.Status.OFFERED, shift__date__gte=today)
        .select_related("shift", "shift__shelter")
        .order_by("shift__date").first())
    if existing is not None:
        return done("already_offered", offer=existing)
    # Existing open Signups only (generation is the organizer
    # generate action); the daily cron tops up offered ones too.
    candidates = (Shift.objects.filter(
        shelter__in=mapped, primary_shift__isnull=True,
        date__gte=today,
        status__in=[Shift.Status.OPEN, Shift.Status.ASSIGNED])
        .select_related("shelter", "shelter__program")
        .order_by("date", "shelter__name"))
    last_guard_reason = ""
    for shift in candidates:
        intent, invite_role = auto_invite_intent(shift)
        if intent is None:
            continue
        if pending_invite_count(shift) >= AUTO_PENDING_TARGET:
            continue
        reason = invite_ineligibility_reason(
            shift, family, auto=True, today=today)
        if reason:
            if reason in ("number_blocked", "membership_not_active",
                          "auto_scheduling_off",
                          "pending_invite_any_source",
                          "recent_service", "auto_frequency_cap",
                          "decline_cooldown", "no_reply_cooldown",
                          "unknown", "opted_out",
                          "no_adult_contact",
                          "minor_no_adult_contact"):
                return done(reason)
            # upcoming_signup / terminal / shelter mismatch are
            # per-Signup: a later Signup may still be clear.
            if reason == "upcoming_signup":
                last_guard_reason = reason
            continue
        created, _skipped = invite_families(
            shift, [family], source=ShiftOffer.Source.AUTO,
            invited_by=actor, today=today, role=invite_role)
        if created:
            return done("offered", offer=created[0], created=True)
    return done(last_guard_reason or "no_open_sunday")


def alternate_shifts(offer, limit=3, offset=0):
    """Three other open Signups to offer after a decline (same shelter first)."""
    # Alternates stay inside the same program.
    # Assigned Signups can still need the invited role (host
    # filled, delivery open). Same-date alternates are not an
    # alternate date. Role must actually be open.
    base = Shift.objects.filter(
        status__in=[Shift.Status.OPEN, Shift.Status.OFFERED,
                    Shift.Status.ASSIGNED],
        date__gt=timezone.localdate(),
        primary_shift__isnull=True,
        shelter__program=offer.shift.shelter.program) \
        .exclude(pk=offer.shift_id).exclude(date=offer.shift.date) \
        .select_related("shelter").order_by("date")
    base = [s for s in base if slot_open(s, offer.role)]
    base_ids = [s.pk for s in base]
    base = Shift.objects.filter(pk__in=base_ids) \
        .select_related("shelter").order_by("date")
    terminal_ids = [s.pk for s in base if has_terminal_invite(offer.family, s)]
    base = base.exclude(pk__in=terminal_ids)
    # Same shelter first, then family's mapped cluster, then rest.
    mapped_ids = {sh.id for sh in mapped_shelters_for_family(
        offer.shift.shelter.program, offer.family)}
    ordered = (list(base.filter(shelter=offer.shift.shelter))
               + [sh for sh in base.exclude(shelter=offer.shift.shelter)
                  if sh.shelter_id in mapped_ids]
               + [sh for sh in base.exclude(shelter=offer.shift.shelter)
                  if sh.shelter_id not in mapped_ids])
    return ordered[offset:offset + limit]


class DeliveryCompletionError(ValueError):
    """Delivery completion refused; `code` says why
    (delivery_before_date, invalid_meals_delivered,
    meals_over_limit) so the app can tell the family the real
    reason instead of guessing."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def validate_meals_delivered(meals, planned_total,
                             organizer_override=False):
    """Meals delivered must be a positive whole number, at most
    twice the Signup's planned total (grouped shelters summed).
    An organizer/coordinator may override the cap (never the
    positive-whole-number rule) when a genuinely larger delivery
    happened. Returns the validated count (None stays None)."""
    if meals is None:
        return None
    if isinstance(meals, bool) or not isinstance(meals, int) \
            or meals <= 0 or meals > MAX_MEALS_DELIVERED:
        raise DeliveryCompletionError(
            "Meals delivered must be a positive whole number.",
            code="invalid_meals_delivered")
    limit = planned_total * 2
    if meals > limit and not organizer_override:
        raise DeliveryCompletionError(
            f"Meals delivered ({meals}) is more than twice the "
            f"planned total ({planned_total}). Ask an organizer "
            "to confirm a larger delivery.",
            code="meals_over_limit")
    return meals


class AcceptOfferError(ValueError):
    """Invite accept refused; `code` says why (signup_passed,
    role_filled, offer_not_open) so app and WhatsApp replies can
    tell the family the real reason instead of guessing."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


@transaction.atomic
def accept_offer(offer, group_nearby=True, role=None):
    """Family accepts an invite and picks a role: host (cook),
    host+delivery, contributor, or delivery. First host wins;
    other invitees may still accept contributor/delivery.
    Nearby shelters club on first team join (group_nearby=False
    opts out).

    Race-safe (issue #138): the primary Signup row is locked and
    the date/slot re-checked inside the transaction, as
    confirm_self_signup does, so a second family accepting at the
    same moment is told the role is filled instead of silently
    displacing the first. The past-date check lives here too
    (issue #142) so the app and WhatsApp paths share it."""
    if role is not None and role not in ShiftOffer.Role.values:
        raise ValueError(f"role must be one of {ShiftOffer.Role.values}")
    primary = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(
            pk=primary_of(offer.shift).pk)
    locked_offer = ShiftOffer.objects.select_for_update().select_related(
        "shift", "family").get(pk=offer.pk)
    chosen = role or locked_offer.role
    if locked_offer.status != ShiftOffer.Status.OFFERED:
        raise AcceptOfferError(
            "This offer is no longer open.", code="offer_not_open")
    if primary.date < timezone.localdate():
        raise AcceptOfferError(
            "That Signup has passed, so it can no longer be "
            "confirmed.", code="signup_passed")
    if offer_expires_at(locked_offer) <= timezone.now():
        raise AcceptOfferError(
            "This invite has expired. Other Signups are open "
            "in the app.", code="offer_expired")
    if locked_offer.source == ShiftOffer.Source.HOST \
            and chosen != locked_offer.role:
        raise AcceptOfferError(
            "This invite is for one role. Open the app to see "
            "other open Signups.", code="invite_role_only")
    if not slot_open(primary, chosen):
        raise AcceptOfferError(
            "That role is already filled. Contributor or another "
            "date may still be open.", code="role_filled")
    if chosen != locked_offer.role:
        locked_offer.role = chosen
        locked_offer.save(update_fields=["role", "updated_at"])
    assign_family(locked_offer.shift, locked_offer.family, chosen,
                  notify=False, group_nearby=group_nearby)
    offer.refresh_from_db()
    shift = offer.shift
    _notify_family(offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                   f"Thank you! Your family is confirmed for {shift.shelter.name} "
                   f"on Sunday {shift.date:%b %d}."
                   + group_summary_text(shift)
                   + " Reminders will follow.",
                   reference_id=offer.id, program=shift.shelter.program,
                   template_kind="confirmed", shift=shift)
    if role_covers(chosen, "cook"):
        # Auto-invite correction (Kamal, Jan 1 2027): the other
        # pending invitees are NOT auto-added as contributors.
        # They are told a host is confirmed and may choose a
        # remaining open role on this Signup, or decline.
        open_roles = [r for r in ("contributor", "delivery")
                      if slot_open(primary, r)]
        for pending in ShiftOffer.objects.filter(
                shift__in=grouped_shifts(primary),
                status=ShiftOffer.Status.OFFERED).select_related(
                "family"):
            if pending.family_id == offer.family_id:
                continue
            choices = (" or ".join(open_roles) if open_roles
                       else "no other role")
            try:
                notify_family(
                    pending.family,
                    f"A host family is confirmed for "
                    f"{primary.shelter.name} on "
                    f"{primary.date:%b %d}. Your invite is still "
                    f"open: you may choose {choices} on this "
                    "Signup in the app, or decline. Nothing is "
                    "assigned unless you accept.",
                    program=primary.shelter.program,
                    reference_id=pending.id, shift=primary,
                    dedupe_key=f"host_filled_choice:{pending.id}")
            except Exception:
                logger.exception("host-filled notify failed")
    notify_organizers(
        shift.shelter.program,
        f"{offer.family.name} accepted the invite "
        f"({chosen.replace('_', ' + ')}) for "
        f"{shift.shelter.name} on {shift.date:%b %d}.",
        shelters=[shift.shelter], reference_type="shift_offer",
        reference_id=offer.id,
        dedupe_prefix=f"invite_accepted:{offer.id}")
    return offer


def decline_offer(offer, reason=""):
    offer.status = ShiftOffer.Status.DECLINED
    offer.responded_at = timezone.now()
    offer.decline_reason = reason or ""
    offer.terminal_reason = (
        ShiftOffer.TerminalReason.SKIPPED if reason == "skip"
        else ShiftOffer.TerminalReason.DECLINED)
    offer.save(update_fields=["status", "responded_at", "decline_reason",
                              "terminal_reason", "updated_at"])
    if (offer.shift.status in (Shift.Status.OPEN, Shift.Status.OFFERED,
                               Shift.Status.ASSIGNED)
            and not offer.shift.offers.filter(
                status=ShiftOffer.Status.ACCEPTED).exists()):
        offer.shift.status = Shift.Status.OPEN
        offer.shift.save(update_fields=["status", "updated_at"])
    verb = "skipped" if reason == "skip" else "declined"
    notify_organizers(
        offer.shift.shelter.program,
        f"{offer.family.name} {verb} the invite for "
        f"{offer.shift.shelter.name} on {offer.shift.date:%b %d}.",
        shelters=[offer.shift.shelter],
        reference_type="shift_offer", reference_id=offer.id,
        dedupe_prefix=f"invite_{verb}:{offer.id}")
    return alternate_shifts(offer)


def record_service_credit(family, shelter, service_date, kind,
                          meals_served, shift=None, party=None,
                          source="app"):
    """Record one family's credited service for a shelter+date.

    One credit per family+shelter+date, whatever recorded it first
    (issue #13): an existing verified record of another kind — an
    imported past service, say — is linked to this Signup/party and
    kept as-is, so imported meals stay authoritative and completing
    in-app never creates a second record that double-counts meals
    or the service itself. Different families (cook vs delivery)
    still each get their own credit.
    """
    existing = None
    if shelter is not None:
        existing = (ServiceRecord.objects
                    .filter(family=family, shelter=shelter,
                            service_date=service_date)
                    .order_by("created_at").first())
    if existing is not None:
        updates = []
        if shift is not None and existing.shift_id is None:
            existing.shift = shift
            updates.append("shift")
        if party is not None and existing.party_id is None:
            existing.party = party
            updates.append("party")
        if not existing.verified:
            existing.verified = True
            updates.append("verified")
        if updates:
            existing.save(update_fields=[*updates, "updated_at"])
        return existing, False
    record, created = ServiceRecord.objects.get_or_create(
        family=family, shelter=shelter, service_date=service_date,
        kind=kind,
        defaults={"shift": shift, "party": party, "source": source,
                  "meals_served": meals_served})
    return record, created


def _credit_families(families, grouped, meals):
    """One service credit per family per shelter. Grouped shelters
    keep their own planned meals; a solo Signup uses `meals`."""
    for grouped_shift in grouped:
        meals_served = (grouped_shift.meals_needed if len(grouped) > 1
                        else meals or grouped_shift.meals_needed)
        for family in families:
            record_service_credit(
                family, grouped_shift.shelter, grouped_shift.date,
                ServiceRecord.Kind.COOK_DELIVERY, meals_served,
                shift=grouped_shift)


def record_unconfirmed_delivery(primary, meals=None,
                                organizer_override=False):
    """Record the service when nobody tapped Delivered.

    A past Signup reaches Waiting for pics by date alone, so the
    host's details, or an organizer marking it ready or posted, can
    be the first confirmation that it was served. Give the team the
    same credit (and hours) Delivered gives. No pics-needed messages:
    that step is over. Does nothing once a delivery is recorded.
    """
    run = DeliveryRun.objects.select_for_update().filter(
        shift=primary).first()
    if run is not None and run.status in (
            DeliveryRun.Status.DELIVERED, DeliveryRun.Status.CONFIRMED):
        return
    grouped = grouped_shifts(primary)
    try:
        validate_meals_delivered(
            meals, sum(g.meals_needed for g in grouped),
            organizer_override=organizer_override)
    except DeliveryCompletionError:
        # An unlikely count never feeds meal totals and awards.
        meals = None
    served = {fam.id: fam for fam in team_families(primary)}
    if run is not None and run.status == DeliveryRun.Status.CANCELLED:
        # The delivery was called off, so that family did not serve
        # unless it also hosted or contributed.
        cook = slot_family(primary, "cook")
        helped = {fam.id for fam in contributor_families(primary)}
        if cook is not None:
            helped.add(cook.id)
        served = {pk: fam for pk, fam in served.items() if pk in helped}
    elif run is not None:
        run.status = DeliveryRun.Status.DELIVERED
        run.delivered_at = timezone.now()
        run.meals_delivered = meals or run.meals_delivered
        run.save(update_fields=[
            "status", "delivered_at", "meals_delivered", "updated_at"])
    ShiftOffer.objects.filter(
        shift__in=grouped, family_id__in=served,
        status=ShiftOffer.Status.ACCEPTED).update(
        status=ShiftOffer.Status.COMPLETED)
    _credit_families(served.values(), grouped, meals)


@transaction.atomic
def complete_delivery(run, meals=None, organizer_override=False,
                      today=None, actor=None):
    """Mark the primary delivery delivered; record verified service.

    Grouped: one run on the primary, stage propagates to linked,
    offers complete on every grouped shift, and a service record
    lands per shelter with that shelter's own meals (per-shelter
    meals preserved; a solo Signup uses meals_delivered).

    Integrity (issue #141): a delivery cannot be completed before
    the Signup date (for anyone, organizers included — a future
    verified service record would feed meal totals and awards),
    and the meal count (supplied now or preset on the run) must be
    a positive whole number within twice the planned total,
    unless an organizer overrides the cap."""
    primary = primary_of(run.shift)
    if run.shift_id != primary.pk:
        existing = DeliveryRun.objects.filter(shift=primary).first()
        if existing is not None and existing.pk != run.pk:
            run = existing
        else:
            run.shift = primary
    grouped = grouped_shifts(primary)
    if primary.date > (today or timezone.localdate()):
        raise DeliveryCompletionError(
            f"This Signup is on {primary.date:%b %d}; delivery can "
            "be marked delivered on or after that date.",
            code="delivery_before_date")
    effective_meals = meals if meals is not None \
        else run.meals_delivered
    validate_meals_delivered(
        effective_meals,
        sum(g.meals_needed for g in grouped),
        organizer_override=organizer_override)
    if primary.status in (Shift.Status.READY_FOR_POST,
                          Shift.Status.COMPLETED):
        # A late tap: the host or an organizer already confirmed this
        # Signup. Never send it back to Waiting for pics.
        record_unconfirmed_delivery(
            primary, effective_meals,
            organizer_override=organizer_override)
        run.refresh_from_db()
        return run
    run.status = DeliveryRun.Status.DELIVERED
    run.delivered_at = timezone.now()
    if meals is not None:
        run.meals_delivered = meals
    run.save()
    # Lifecycle: delivered Signup waits for host pics/details, then
    # organizer post, only then Completed.
    primary.status = Shift.Status.WAITING_FOR_PICS
    primary.save(update_fields=["status", "updated_at"])
    _propagate_status(primary)
    # Host, contributors and delivery all served; each family
    # gets its own credit (cook-together guests became
    # contributors, so their credit lands here on completion).
    served = {run.family_id: run.family}
    cook = slot_family(primary, "cook")
    if cook is not None:
        served[cook.id] = cook
    for fam in contributor_families(primary):
        served[fam.id] = fam
    ShiftOffer.objects.filter(
        shift__in=grouped, status=ShiftOffer.Status.ACCEPTED).update(
        status=ShiftOffer.Status.COMPLETED)
    _credit_families(served.values(), grouped, run.meals_delivered)
    places = ", ".join(g.shelter.name for g in grouped)
    notify_team_families(
        primary,
        f"Delivery is complete for {places} on "
        f"{primary.date:%b %d}. Thank you for serving. Pictures "
        "and Signup details are needed next for the thank-you "
        "post.",
        actor=actor,
        exclude_family_ids=[cook.id] if cook else [],
        reference_type="delivery_run",
        dedupe_prefix=f"delivery_completed:{primary.id}")
    if cook is not None and _actor_family_id(actor) != cook.id:
        _notify_family(
            cook, "",
            f"Thank you for cooking for {places} on "
            f"{primary.date:%b %d}. Please open the app to add "
            "your pictures and Signup details for the thank-you "
            "post.",
            reference_id=primary.id,
            program=primary.shelter.program,
            template_kind="signup_pics_needed", shift=primary,
            reference_type="delivery_run",
            dedupe_key=f"pics_needed:{primary.id}:{cook.id}")
    notify_organizers(
        primary.shelter.program,
        f"Delivery is complete for {places} on "
        f"{primary.date:%b %d} ({run.meals_delivered or ''} "
        "meals). The Signup is waiting for pictures/details.",
        actor=actor, shelters=[g.shelter for g in grouped],
        reference_type="delivery_run", reference_id=primary.id,
        dedupe_prefix=f"delivery_completed_org:{primary.id}")
    from . import feed

    feed.emit_delivered(run, actor=actor)
    return run


def send_due_reminders(today=None):
    """1-month and 1-week reminders for accepted offers. Returns count sent.

    Only the nearest window fires (issue #139): a family joining
    within 7 days gets the 1-week reminder only, never both at
    once; the 1-month window is 8-30 days out. Run daily from
    cron / a management command in production.
    """
    today = today or timezone.localdate()
    sent = 0
    offers = ShiftOffer.objects.filter(
        status=ShiftOffer.Status.ACCEPTED, shift__date__gte=today,
        shift__primary_shift__isnull=True).select_related(
        "shift", "shift__shelter", "family")
    for offer in offers:
        days = (offer.shift.date - today).days
        if days <= 7:
            if offer.reminder_1week_sent_at is not None:
                continue
            log = _notify_family(offer.family, settings.WHATSAPP_REMINDER_1WEEK_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"this Signup {offer.shift.date:%b %d}. "
                           f"Menu: {', '.join(m.name for m in offer.shift.menu_items.all()) or 'to be chosen'}."
                           + group_summary_text(offer.shift) + " "
                           "Need a substitute? Reply and we will help.",
                           reference_id=offer.id,
                           program=offer.shift.shelter.program,
                           template_kind="reminder_1week",
                           shift=offer.shift,
                           dedupe_key=f"reminder_1week:{offer.id}")
            # WhatsApp-blocked: inbox landed once (deduped), but
            # do not mark sent — a later re-opt-in still gets the
            # WhatsApp reminder inside the window.
            if log is not None and log.status not in ("blocked", "failed"):
                offer.reminder_1week_sent_at = timezone.now()
                offer.save(update_fields=["reminder_1week_sent_at", "updated_at"])
                sent += 1
        elif days <= 30 and offer.reminder_1month_sent_at is None:
            log = _notify_family(offer.family, settings.WHATSAPP_REMINDER_1MONTH_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"on Sunday {offer.shift.date:%b %d}. "
                           f"Menu: {', '.join(m.name for m in offer.shift.menu_items.all()) or 'to be chosen'}."
                           + group_summary_text(offer.shift) + " "
                           "Need a substitute? Reply and we will help.",
                           reference_id=offer.id,
                           program=offer.shift.shelter.program,
                           template_kind="reminder_1month",
                           shift=offer.shift,
                           dedupe_key=f"reminder_1month:{offer.id}")
            if log is not None and log.status not in ("blocked", "failed"):
                offer.reminder_1month_sent_at = timezone.now()
                offer.save(update_fields=["reminder_1month_sent_at", "updated_at"])
                sent += 1
    return sent


def request_replacement(offer, note="", candidate_families=()):
    """Open a replacement request; the family stays assigned until a
    claim is confirmed, so the shift is never silently unstaffed.
    Other program volunteers see it via GET replacements/ and claim."""
    offer.replacement_requested_at = timezone.now()
    offer.save(update_fields=["replacement_requested_at", "updated_at"])
    req, _ = ReplacementRequest.objects.get_or_create(
        shift=offer.shift, requested_by_family=offer.family, role=offer.role,
        status__in=[ReplacementRequest.Status.OPEN,
                    ReplacementRequest.Status.CLAIMED],
        defaults={"offer": offer, "note": note or "",
                  "status": ReplacementRequest.Status.OPEN})
    candidates = [f for f in candidate_families
                  if f.id != offer.family_id]
    if candidates:
        merged = list(dict.fromkeys(
            [*(req.candidate_family_ids or []),
             *[str(f.id) for f in candidates]]))
        req.candidate_family_ids = merged
        req.save(update_fields=["candidate_family_ids", "updated_at"])
        notify_replacement_candidates(req, candidates)
    notify_organizers(
        offer.shift.shelter.program,
        f"{offer.family.name} needs a substitute for "
        f"{offer.shift.shelter.name} on {offer.shift.date:%b %d}.",
        shelters=[offer.shift.shelter],
        reference_type="replacement_request", reference_id=req.id,
        dedupe_prefix=f"substitute_requested:{req.id}")
    return req


def notify_replacement_candidates(req, families):
    """Send replacement_needed to explicitly chosen candidate families.

    Deliberately not automatic on request creation: an organizer (or
    a future ranked shortlist) chooses who is asked, so enabling the
    live provider can never broadcast to the whole volunteer list.
    Opt-in policy is enforced per family by _notify_family.
    """
    logs = []
    for family in families:
        if family.id == req.requested_by_family_id:
            continue
        logs.append(_notify_family(
            family, settings.WHATSAPP_REPLACEMENT_TEMPLATE,
            f"{req.requested_by_family.name} asks if your family can "
            f"take over as {req.role.replace('_', ' + ')} for "
            f"{req.shift.shelter.name} on {req.shift.date:%b %d}. "
            f"Open the app to accept; accepting assigns the role.",
            reference_id=req.id, program=req.shift.shelter.program,
            template_kind="replacement", shift=req.shift,
            reference_type="replacement_request"))
    return logs


def _blocked_log(family, template, body, phone, reason, reference_id,
                 program, reference_type="shift_offer"):
    from apps.communications.models import NotificationLog

    return NotificationLog.objects.create(
        program=program, phone=phone or "", template=template, body=body,
        payload={"blocked_reason": reason, "family_id": str(family.id)},
        status=NotificationLog.Status.BLOCKED, error=reason,
        reference_type=reference_type,
        reference_id=str(reference_id or ""))


def _notify_family(family, template, body, reference_id="", program=None,
                   template_kind=None, shift=None, party=None,
                   reference_type="shift_offer", dedupe_key="",
                   whatsapp_block_reason=""):
    """One family notice through the central dispatch.

    Inbox+push always land for the adult contact (WhatsApp-off
    never silences the app); WhatsApp sends only when the central
    eligibility check passes (adult, not STOP/opted-out/blocked/
    555, opt-in policy, configured template). The first WhatsApp
    to a non-user volunteer is preceded once by an introduction.
    Minors never receive either channel: routed to the adult
    contact, or inbox-only to an adult login with no phone.
    Returns the NotificationLog (sent/dev/blocked/failed).
    """
    from apps.communications.optin import (
        adult_contact,
        get_opt_in,
        welcome_body,
    )
    from apps.communications.providers import (
        template_param_text,
        whatsapp_eligibility,
    )
    from apps.communications.resolution import resolve_template

    if program is None:
        if shift is not None:
            program = shift.shelter.program
        elif party is not None:
            program = party.program or (
                party.shift.shelter.program if party.shift_id else None)
        else:
            membership = family.program_memberships.filter(
                status="active").select_related("program").first()
            program = membership.program if membership else None
    if shift is not None:
        shift = primary_of(shift)
    elif party is not None and party.shift_id:
        shift = primary_of(party.shift)
    member, minor_only = adult_contact(family)
    if member is None:
        # Adult login without a phone still gets inbox+push.
        adult_login = next(
            (m for m in family.members.all()
             if m.user_id and not m.is_minor
             and m.relationship != "child"), None)
        if adult_login is not None:
            from apps.communications.app_notifications import _deep_link

            return send_whatsapp(
                "", template, body=body, user=adult_login.user,
                reference_type=reference_type,
                reference_id=reference_id, program=program,
                template_kind=template_kind, family=family,
                dedupe_key=dedupe_key,
                whatsapp_block_reason="no_adult_phone",
                deep_link=_deep_link(
                    template_kind or "", reference_type, reference_id,
                    shift_id=shift.id if shift is not None else None))
        return _blocked_log(
            family, template or template_kind or "", body,
            minor_only.phone if minor_only else "",
            "minor_no_adult_contact" if minor_only
            else "no_adult_contact",
            reference_id, program, reference_type=reference_type)
    # Invite fallback: signup_invite template not configured yet ->
    # WhatsApp uses the approved offer template (3 params, accept/
    # decline buttons); the inbox keeps all three invite actions.
    whatsapp_kind = template_kind
    inbox_actions = None
    if template_kind == "signup_invite":
        if not resolve_template(program, "signup_invite", fallback=""):
            whatsapp_kind = "offer"
            template = resolve_template(
                program, "offer",
                fallback=settings.WHATSAPP_OFFER_TEMPLATE)
        inbox_actions = [
            {"kind": "signup_invite", "action": action,
             "label": label,
             "payload": button_payload(
                 "signup_invite", action, reference_id)}
            for action, label in (
                ("accept", "Yes, we can serve"),
                ("other_date", "Other date"),
                ("skip", "Skip"))]
    eligible, _reason, _resolved = whatsapp_eligibility(
        member.phone, template_kind=template_kind, program=program,
        template=template, user=member.user, family=family,
        reference_type=reference_type, whatsapp_kind=whatsapp_kind,
        whatsapp_block_reason=whatsapp_block_reason)
    record = get_opt_in(program, family) if program else None
    if eligible and record is not None \
            and record.intro_sent_at is None and \
            not family.members.filter(user__isnull=False).exists():
        intro = send_whatsapp(
            member.phone, settings.WHATSAPP_INTRO_TEMPLATE,
            body=welcome_body(program),
            payload={"template_params": [first_name(member.name)],
                     "button_payloads": [
                         button_payload("intro", a, family.id)
                         for a in ("yes", "manual", "leave")]},
            user=member.user, reference_type="program_intro",
            reference_id=record.id, program=program,
            template_kind="intro", family=family)
        if intro.status in ("sent", "dev"):
            record.intro_sent_at = timezone.now()
            record.save(update_fields=["intro_sent_at", "updated_at"])
    # Secure action link only rides an actual WhatsApp to a
    # phone-only family; the inbox body is URL-stripped anyway.
    if eligible and (shift is not None or party is not None):
        from .action_links import create_action_link, family_has_login

        if not family_has_login(family):
            link_party = party
            if link_party is None and shift is not None:
                link_party = shift.parties.order_by(
                    "created_at").first()
                if link_party is not None and \
                        link_party.host_family_id != family.id:
                    link_party = None
            _, _, url = create_action_link(
                family, party=link_party, shift=shift, program=program)
            body = (f"{body}\n\nNo app needed — your secure link to "
                    f"view the invite card and upload pictures: {url}")
    payload = {}
    places = (", ".join(g.shelter.name for g in grouped_shifts(shift))
              if shift is not None else "your Signup")
    date_text = (f"Sunday, {shift.date:%B %d}" if shift is not None
                 else f"Sunday, {party.date:%B %d}" if party is not None
                 else "your Signup date")
    if template_kind == "signup_invite" and shift is not None:
        if whatsapp_kind == "signup_invite":
            payload["template_params"] = [
                first_name(member.name),
                str(group_total_meals(shift)), places, date_text,
                signup_invite_elapsed_service_phrase(program, family)]
        else:  # offer fallback arity
            payload["template_params"] = [
                first_name(member.name), places, date_text]
    elif template_kind == "signup_update":
        payload["template_params"] = [
            first_name(member.name), places, date_text,
            template_param_text(body)]
    elif template_kind == "signup_pics_needed":
        payload["template_params"] = [
            first_name(member.name), places, date_text]
    elif template_kind in ("offer", "confirmed", "reminder_1month",
                           "reminder_1week", "replacement",
                           "service_completed") and shift is not None:
        payload["template_params"] = [
            first_name(member.name), places, date_text]
    wa_actions = {
        "offer": ("accept", "decline"),
        "reminder_1month": ("confirm", "substitute"),
        "reminder_1week": ("confirm", "substitute"),
        "replacement": ("cover", "decline"),
    }.get(whatsapp_kind or "")
    if wa_actions:
        payload["button_payloads"] = [
            button_payload(whatsapp_kind, a, reference_id)
            for a in wa_actions]
    from apps.communications.app_notifications import _deep_link

    return send_whatsapp(
        member.phone, template, body=body, payload=payload,
        user=member.user, reference_type=reference_type,
        reference_id=reference_id, program=program,
        template_kind=template_kind, family=family,
        dedupe_key=dedupe_key, inbox_actions=inbox_actions,
        whatsapp_kind=whatsapp_kind,
        whatsapp_block_reason=whatsapp_block_reason,
        deep_link=_deep_link(
            template_kind or "", reference_type, reference_id,
            shift_id=shift.id if shift is not None else None))


def notify_family(family, body, program=None, reference_id="",
                  shift=None, party=None, reference_type="shift_offer",
                  dedupe_key=""):
    """Generic Signup update to one family (signup_update template,
    config-gated; inbox+push until Meta approves it). Never the
    sunday_confirmed template: a cancellation is not a confirmation."""
    return _notify_family(
        family, "", body, reference_id=reference_id, program=program,
        template_kind="signup_update", shift=shift, party=party,
        reference_type=reference_type, dedupe_key=dedupe_key)


def _actor_family_id(actor):
    if actor is None:
        return None
    from apps.core.permissions import get_user_family

    fam = get_user_family(actor)
    return fam.id if fam else None


def notify_team_families(shift, body, actor=None, exclude_family_ids=(),
                         reference_type="shift", dedupe_prefix=""):
    """Signup update to every accepted team family except the
    actor's family (and explicit exclusions), deduped per family
    when dedupe_prefix is given. Best-effort; returns count."""
    primary = primary_of(shift)
    excluded = {str(x) for x in exclude_family_ids if x}
    actor_fam = _actor_family_id(actor)
    if actor_fam:
        excluded.add(str(actor_fam))
    # Test-team changes never notify real volunteers (#245); test
    # families still get their own, and a real family whose member
    # explicitly turned the debug toggle on opted in to test data.
    actor_is_test = False
    if actor_fam:
        from apps.families.models import Family as _Family

        actor_is_test = _Family.objects.filter(
            pk=actor_fam, is_demo=True).exists()
    sent = 0
    seen = set()
    for fam in team_families(primary):
        if str(fam.id) in excluded or fam.id in seen:
            continue
        if actor_is_test and not fam.is_demo:
            from apps.core.test_families import show_test_data

            member_users = [m.user for m in fam.members.all()
                            if m.user_id]
            if not any(show_test_data(u) for u in member_users):
                continue
        seen.add(fam.id)
        try:
            notify_family(
                fam, body, program=primary.shelter.program,
                reference_id=primary.id, shift=primary,
                reference_type=reference_type,
                dedupe_key=(f"{dedupe_prefix}:{fam.id}"
                            if dedupe_prefix else ""))
            sent += 1
        except Exception:
            logger.exception("team notification failed")
    return sent


def organizer_recipients(program, shelters=()):
    """Program supervisors + shelter coordinators, deduped by user."""
    from apps.programs.models import ProgramSupervisor
    from apps.shelters.models import CoordinatorAssignment

    users = {}
    if program is not None:
        for row in ProgramSupervisor.objects.filter(
                program=program, is_active=True).select_related("user"):
            users[row.user_id] = row.user
    shelter_ids = [s.id for s in shelters if s is not None]
    if shelter_ids:
        for row in CoordinatorAssignment.objects.filter(
                shelter_id__in=shelter_ids,
                is_active=True).select_related("user"):
            users[row.user_id] = row.user
    return list(users.values())


def notify_organizers(program, body, actor=None, shelters=(),
                      reference_type="organizer_alert",
                      reference_id="", dedupe_prefix="",
                      shift=None, section=None):
    """Organizer alert: inbox+push always, WhatsApp only when the
    organizer_alert template is configured and the organizer is
    eligible. Actor excluded, recipients deduped. Returns count."""
    from apps.communications.app_notifications import _deep_link
    from apps.communications.providers import template_param_text

    actor_is_test = False
    actor_fam = _actor_family_id(actor)
    if actor_fam:
        from apps.families.models import Family as _Family

        actor_is_test = _Family.objects.filter(
            pk=actor_fam, is_demo=True).exists()
    sent = 0
    for user in organizer_recipients(program, shelters):
        if actor is not None and user.id == actor.id:
            continue
        if actor_is_test:
            from apps.core.test_families import show_test_data

            if not show_test_data(user):
                continue
        try:
            send_whatsapp(
                user.phone or "", "", body=body,
                payload={"template_params": [
                    first_name(getattr(user, "name", "")),
                    template_param_text(body)]},
                user=user, reference_type=reference_type,
                reference_id=reference_id, program=program,
                template_kind="organizer_alert",
                dedupe_key=(f"{dedupe_prefix}:{user.id}"
                            if dedupe_prefix else ""),
                deep_link=_deep_link(
                    "organizer_alert", reference_type, reference_id,
                    shift_id=(primary_of(shift).id
                              if shift is not None else None),
                    section=section))
            sent += 1
        except Exception:
            logger.exception("organizer notification failed")
    return sent

def notify_menu_changed(shift, actor, summary):
    """Menu decision/change -> team families except the actor's."""
    primary = primary_of(shift)
    return notify_team_families(
        primary,
        f"Menu update for {primary.shelter.name} on "
        f"{primary.date:%b %d}: {summary} Open the app for the "
        "menu and supplies list.",
        actor=actor, reference_type="shift_menu")


def notify_supply_changed(shift, actor, summary):
    """Supply claim/release/brought/checkoff -> team except actor."""
    primary = primary_of(shift)
    return notify_team_families(
        primary,
        f"Supplies update for {primary.shelter.name} on "
        f"{primary.date:%b %d}: {summary} Open the app for the "
        "supplies list.",
        actor=actor, reference_type="shift_supplies")


def notify_photo_uploaded(shift, actor):
    """First photo(s) of the day -> organizers + host (actor's
    family excluded). Deduped per Signup per day so a batch of
    uploads is one notice, not twenty."""
    if shift is None:
        return 0
    primary = primary_of(shift)
    day = timezone.localdate().isoformat()
    sent = notify_organizers(
        primary.shelter.program,
        f"Pictures were uploaded for {primary.shelter.name} on "
        f"{primary.date:%b %d}. Open the app to review them for "
        "the thank-you post.",
        actor=actor, shelters=[primary.shelter],
        reference_type="shift_photo", reference_id=primary.id,
        dedupe_prefix=f"photo_uploaded_org:{primary.id}:{day}")
    cook = slot_family(primary, "cook")
    if cook is not None and _actor_family_id(actor) != cook.id:
        notify_family(
            cook,
            f"Pictures were uploaded for your Signup at "
            f"{primary.shelter.name} on {primary.date:%b %d}. "
            "Open the app to confirm the details for the "
            "thank-you post.",
            program=primary.shelter.program,
            reference_id=primary.id, shift=primary,
            reference_type="shift_photo",
            dedupe_key=f"photo_uploaded_host:{primary.id}:{day}")
        sent += 1
    return sent


def notify_delivery_status(run, actor, status):
    """Delivery status change (cooking/en route/confirmed/
    cancelled) -> team except actor, organizers on cancel.
    Delivered is handled by complete_delivery."""
    primary = primary_of(run.shift)
    labels = {
        "cooking": "Cooking has started",
        "en_route": "The delivery is on its way",
        "confirmed": "The shelter confirmed the delivery",
        "cancelled": "The delivery was cancelled",
        "planned": "The delivery is planned",
    }
    label = labels.get(status)
    if label is None:
        return 0
    sent = notify_team_families(
        primary,
        f"{label} for {primary.shelter.name} on "
        f"{primary.date:%b %d}.",
        actor=actor, reference_type="delivery_run",
        dedupe_prefix=f"delivery_status:{primary.id}:{status}:"
                      f"{timezone.localdate().isoformat()}")
    if status == "cancelled":
        sent += notify_organizers(
            primary.shelter.program,
            f"The delivery for {primary.shelter.name} on "
            f"{primary.date:%b %d} was cancelled. Please check "
            "the Signup in the app.",
            actor=actor, shelters=[primary.shelter],
            reference_type="delivery_run", reference_id=primary.id,
            dedupe_prefix=f"delivery_cancelled_org:{primary.id}")
    return sent


# --- Assignment core: cook / delivery slots ---------------------------
# A shift has two slots (cook, delivery). One family may hold both
# (role=cook_delivery) or two families split them. All assignment
# paths (offer accept, coordinator assign, application approval,
# replacement confirmation) funnel through assign_family() so offers,
# the delivery run, the cooking party, and shift status stay in sync.

SLOTS = ("cook", "delivery")


def role_covers(role, slot):
    return role == ShiftOffer.Role.COOK_DELIVERY or role == slot


def accepted_offers(shift):
    return list(shift.offers.filter(
        status__in=[ShiftOffer.Status.ACCEPTED, ShiftOffer.Status.COMPLETED])
        .select_related("family"))


def slot_family(shift, slot):
    for offer in accepted_offers(shift):
        if role_covers(offer.role, slot):
            return offer.family
    return None


def host_needed(shift):
    """Host priority (Kamal, Jan 2 2027): no host, or a live
    substitute search, means the only join is Join as Host.
    Contributor/delivery joins and delivery auto-invites wait
    until a host is set; the host then opens other roles."""
    primary = primary_of(shift)
    if slot_family(primary, "cook") is None:
        return True
    return ReplacementRequest.objects.filter(
        shift__in=grouped_shifts(primary),
        status__in=[ReplacementRequest.Status.OPEN,
                    ReplacementRequest.Status.CLAIMED]).exists()


def open_role_intent(shift):
    """(intent, invite role), host first (Kamal, Jan 2 2027):
    host open = Host-intent even when delivery is also open;
    delivery invites only after a host is mapped/set."""
    primary = primary_of(shift)
    if slot_family(primary, "cook") is None:
        return "host", ShiftOffer.Role.COOK
    if slot_family(primary, "delivery") is None:
        return "delivery", ShiftOffer.Role.DELIVERY
    return None, None


def auto_invite_intent(shift):
    """Auto invites follow host priority: host invites first,
    delivery invites only after host set, and no auto invites
    while a substitute search is live (that flow asks its own
    families)."""
    primary = primary_of(shift)
    if (primary.status == Shift.Status.ASSIGNED
            and slot_family(primary, "cook") is None):
        # Assigned with no host is inconsistent data, not an invite.
        return None, None
    if ReplacementRequest.objects.filter(
            shift__in=grouped_shifts(primary),
            status__in=[ReplacementRequest.Status.OPEN,
                        ReplacementRequest.Status.CLAIMED]).exists():
        return None, None
    return open_role_intent(primary)


def has_recorded_service(shift):
    """Service evidence that beats auto-cancel: host details,
    consented pics, delivered/confirmed delivery, service
    credit, or a completed offer on the grouped Signup."""
    primary = primary_of(shift)
    grouped = grouped_shifts(primary)
    if primary.host_submitted_at or primary.posted_at:
        return True
    if primary.photos.filter(consent_confirmed=True).exists():
        return True
    if DeliveryRun.objects.filter(
            shift__in=grouped,
            status__in=[DeliveryRun.Status.DELIVERED,
                        DeliveryRun.Status.CONFIRMED]).exists():
        return True
    if ServiceRecord.objects.filter(shift__in=grouped).exists():
        return True
    return ShiftOffer.objects.filter(
        shift__in=grouped,
        status=ShiftOffer.Status.COMPLETED).exists()


def past_unfilled_info(shift, today=None):
    """Grace-week state for a past Signup with host/delivery open.

    None when not past, cancelled/completed, or both jobs filled.
    Recorded service (or waiting/ready stored status) returns
    flagged info with no auto-cancel date: a recording gap for
    the organizer, never an auto-cancel."""
    today = today or timezone.localdate()
    primary = primary_of(shift)
    if primary.date >= today or primary.status in (
            Shift.Status.CANCELLED, Shift.Status.COMPLETED):
        return None
    intent, _role = open_role_intent(primary)
    if intent is None:
        return None
    missing = []
    if slot_family(primary, "cook") is None:
        missing.append("host")
    if slot_family(primary, "delivery") is None:
        missing.append("delivery")
    reason = (Shift.CancelReason.NO_HOST_FOUND if "host" in missing
              else Shift.CancelReason.NO_DELIVERY_FOUND)
    recorded = has_recorded_service(primary) or primary.status in (
        Shift.Status.WAITING_FOR_PICS, Shift.Status.READY_FOR_POST)
    has_host = "host" not in missing
    auto_cancel_date = (None if recorded or has_host else
                        primary.date + timedelta(
                            days=AUTO_CANCEL_GRACE_DAYS))
    auto_complete_date = (
        primary.date + timedelta(days=AUTO_COMPLETE_AFTER_DAYS)
        if has_host else None)
    missing_label = ("host/delivery" if len(missing) == 2
                     else missing[0])
    label = f"Past · no {missing_label} found"
    if auto_cancel_date is not None:
        label += f" · auto-cancels {auto_cancel_date:%b %d}"
    elif auto_complete_date is not None and not recorded:
        label += (f" · auto-completes "
                  f"{auto_complete_date:%b %d}")
    return {
        "missing_roles": missing,
        "open_role_intent": intent,
        "cancel_reason": reason,
        "auto_cancel_date": (auto_cancel_date.isoformat()
                             if auto_cancel_date else None),
        "auto_complete_date": (auto_complete_date.isoformat()
                               if auto_complete_date else None),
        "recorded_service": recorded,
        "needs_organizer_flag": recorded and not has_host,
        "label": label,
    }


TERMINAL_INVITE_REASONS = (
    ShiftOffer.TerminalReason.DECLINED,
    ShiftOffer.TerminalReason.SKIPPED,
    ShiftOffer.TerminalReason.EXPIRED,
    ShiftOffer.TerminalReason.CANCELLED,
    ShiftOffer.TerminalReason.ALTERNATE_TAKEN,
)


def contributor_families(shift):
    """Accepted contributor families on the primary Signup."""
    primary = primary_of(shift)
    return [o.family for o in accepted_offers(primary)
            if o.role == ShiftOffer.Role.CONTRIBUTOR]


def contributor_count(shift):
    return len(contributor_families(shift))


def team_families(shift):
    """Host, contributors, delivery on the primary (unique)."""
    primary = primary_of(shift)
    seen, out = set(), []
    for offer in accepted_offers(primary):
        if offer.family_id not in seen:
            seen.add(offer.family_id)
            out.append(offer.family)
    return out


def is_team_member(user, shift):
    """Accepted host/contributor/delivery family on the primary."""
    from apps.core.permissions import get_user_family

    fam = get_user_family(user)
    if fam is None:
        return False
    return fam.id in {f.id for f in team_families(shift)}


def can_see_payment_handles(user, shift):
    """Signup team + organizers only (Phase 3). Nobody else, ever:
    not other volunteers, not public/share/WhatsApp payloads."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    from apps.core.permissions import is_coordinator

    primary = primary_of(shift)
    return bool(is_team_member(user, primary)
                or is_coordinator(user, program=primary.shelter.program))


def payment_handles_payload(user, shift):
    """Host family's Zelle/Venmo/PayPal for team+organizers, else
    None. Empty handles are omitted; all empty -> None."""
    if not can_see_payment_handles(user, shift):
        return None
    host = slot_family(primary_of(shift), "cook")
    if host is None:
        return None
    primary = primary_of(shift)
    if primary.payment_scope == "signup_only":
        handles = {
            "host_family": host.name,
            "display_name": primary.signup_payment_display_name or "",
            "zelle": primary.signup_zelle_handle or "",
            "venmo": primary.signup_venmo_handle or "",
            "paypal": primary.signup_paypal_handle or "",
            "scope": "signup_only",
        }
    else:
        handles = {
            "host_family": host.name,
            "display_name": host.payment_display_name or "",
            "zelle": host.zelle_handle or "",
            "venmo": host.venmo_handle or "",
            "paypal": host.paypal_handle or "",
            "scope": "family_default",
        }
    if not (handles["zelle"] or handles["venmo"] or handles["paypal"]):
        return None
    return handles


def contribute_cta_payload(user, shift):
    """For non-team volunteers: invite to contribute supplies or
    pay for supplies, WITHOUT any payment handles. Handles appear
    only after joining the team. None for team/organizers (they
    already see the real thing) and when there is no host yet."""
    primary = primary_of(shift)
    if slot_family(primary, "cook") is None:
        return None
    if can_see_payment_handles(user, primary):
        return None
    return {
        "can_contribute_supplies": primary.menu_mode == "in_app",
        "can_pay_for_supplies": True,
        "message": ("Join this Signup as a contributor to claim "
                    "supplies or pay the host for supplies. Payment "
                    "details are shared with the Signup team only."),
    }


def supply_claim_rows(primary):
    """Live claims (claimed/brought), first-come order."""
    from apps.core.utils import display_name

    return [{
        "id": str(c.id), "line_key": c.line_key,
        "family_id": str(c.family_id),
        "family_name": display_name(c.family.name),
        "quantity": c.quantity_text, "status": c.status,
        "_family_is_demo": bool(c.family.is_demo),
        "created_at": c.created_at.isoformat() if c.created_at else None,
    } for c in primary.supply_claims.filter(
        status__in=["claimed", "brought"])
        .select_related("family").order_by("created_at")]


def slot_open(shift, role):
    """True if `role` can still be taken. Contributor joining is
    instant while the host plan keeps it open and under any cap
    (Kamal, Jan 1 2027, replacing unlimited); delivery joining
    needs help wanted + delivery open. Host+delivery by one family
    stays allowed when delivery is closed to others (host delivers)."""
    primary = primary_of(shift)
    if role in (ShiftOffer.Role.CONTRIBUTOR,
                ShiftOffer.Role.DELIVERY) and host_needed(primary):
        return False
    if role == ShiftOffer.Role.CONTRIBUTOR:
        if not primary.contributors_open:
            return False
        return (primary.contributor_cap is None
                or contributor_count(primary) < primary.contributor_cap)
    if role == ShiftOffer.Role.DELIVERY:
        if not (primary.delivery_open
                and primary.delivery_help_needed):
            return False
        return slot_family(primary, "delivery") is None
    return all(slot_family(primary, slot) is None
               for slot in SLOTS if role_covers(role, slot))


def role_closed_reason(shift, role):
    """Plain reason a role is closed by the host plan, or ''."""
    primary = primary_of(shift)
    if role in (ShiftOffer.Role.CONTRIBUTOR,
                ShiftOffer.Role.DELIVERY) and host_needed(primary):
        return ("This Signup needs a host first. Join as host, "
                "or wait until a host is set and opens other roles.")
    if role == ShiftOffer.Role.CONTRIBUTOR:
        if not primary.contributors_open:
            return "The host has closed contributor joins for this Signup."
        if (primary.contributor_cap is not None
                and contributor_count(primary) >= primary.contributor_cap):
            return "The contributor team is full for this Signup."
    if role == ShiftOffer.Role.DELIVERY and not (
            primary.delivery_open and primary.delivery_help_needed):
        return "Delivery help is not open for this Signup."
    return ""


def has_terminal_invite(family, shift):
    """Never re-invite: family declined/skipped/expired/cancelled/
    took an alternate for this Signup (primary or any linked
    shelter in its group). Manual self-signup is the family's own
    choice and is not blocked by this check."""
    primary = primary_of(shift)
    grouped_ids = [g.pk for g in grouped_shifts(primary)]
    return ShiftOffer.objects.filter(
        family=family, shift_id__in=grouped_ids,
        status__in=[ShiftOffer.Status.DECLINED,
                    ShiftOffer.Status.EXPIRED,
                    ShiftOffer.Status.CANCELLED],
    ).filter(
        Q(terminal_reason__in=TERMINAL_INVITE_REASONS)
        | Q(status__in=[ShiftOffer.Status.DECLINED,
                        ShiftOffer.Status.EXPIRED])
    ).exists()


def invite_expires_at(shift, offered_at=None):
    """3 days, or the Signup date if sooner (end of that day)."""
    offered_at = offered_at or timezone.now()
    from datetime import datetime
    from datetime import time as dt_time
    signup_end = timezone.make_aware(
        datetime.combine(shift.date, dt_time.max))
    return min(offered_at + timedelta(days=3), signup_end)


def create_invite(shift, family, role=ShiftOffer.Role.COOK_DELIVERY,
                  source=ShiftOffer.Source.AUTO, invited_by=None,
                  override_terminal=False):
    """Create a pending invite, enforcing never-re-invite and one
    live invite per family + Signup. Returns None if blocked.
    override_terminal is organizer-only explicit lookup/add of a
    family whose earlier invite declined/expired (Kamal Dec 28);
    auto invites never override."""
    primary = primary_of(shift)
    if not override_terminal and has_terminal_invite(family, primary):
        return None
    if ShiftOffer.objects.filter(
            shift__in=grouped_shifts(primary), family=family,
            status__in=[ShiftOffer.Status.OFFERED,
                        ShiftOffer.Status.ACCEPTED]).exists():
        return None
    return ShiftOffer.objects.create(
        shift=primary, family=family, role=role, source=source,
        invited_by=invited_by,
        expires_at=invite_expires_at(primary))

# --- Invite engine: eligibility, candidates, sending -------------

def _auto_guard_reasons(primary, family_ids, today):
    """Bulk anti-nagging guard reasons for auto invites.

    Returns {family_id: (strict_reason, urgency_reason)} where
    urgency_reason drops the relaxable recent-service/frequency
    guards. "" means the guards pass. Offers on the target Signup
    group itself are excluded: those surface as the more precise
    already_invited_or_team / terminal_invite reasons. Windows:
    upcoming host/delivery accepted date within 30 days of today
    or of the target date (contributor 21); verified service or a
    completed/accepted Signup within the last 30 days; any pending
    invite for a future Signup; an auto invite sent <30 days ago;
    decline/skip <30 days ago; expiry (no reply) <45 days ago.
    Decline/no-reply count from any source: the family already
    said not-now, or did not answer, whoever asked."""
    family_ids = list(dict.fromkeys(family_ids or []))
    if not family_ids:
        return {}
    grouped_ids = [g.pk for g in grouped_shifts(primary)]
    pending, upcoming, recent = set(), set(), set()
    decline, no_reply, frequency = set(), set(), set()

    offers = ShiftOffer.objects.filter(
        family_id__in=family_ids).exclude(
        shift_id__in=grouped_ids).exclude(
        shift__status=Shift.Status.CANCELLED)
    # Any pending invite, any source: one open ask at a time.
    pending.update(offers.filter(
        status=ShiftOffer.Status.OFFERED,
        shift__date__gte=today).values_list("family_id", flat=True))
    # Upcoming accepted commitment near today or near the target.
    for family_id, role, accepted_role, shift_date in offers.filter(
            status__in=[ShiftOffer.Status.ACCEPTED,
                        ShiftOffer.Status.COMPLETED],
            shift__date__gte=today).values_list(
                "family_id", "role", "accepted_role", "shift__date"):
        window = (AUTO_UPCOMING_CONTRIBUTOR_DAYS
                  if (accepted_role or role)
                  == ShiftOffer.Role.CONTRIBUTOR
                  else AUTO_UPCOMING_HOST_DELIVERY_DAYS)
        if (shift_date - today).days <= window or \
                abs((shift_date - primary.date).days) <= window:
            upcoming.add(family_id)
    # Served recently: accepted/completed Signup in the window
    # (verified service records below cover recorded service with
    # no surviving offer row).
    recent.update(offers.filter(
        status__in=[ShiftOffer.Status.ACCEPTED,
                    ShiftOffer.Status.COMPLETED],
        shift__date__gte=today - timedelta(
            days=AUTO_RECENT_SERVICE_DAYS),
        shift__date__lte=today).values_list("family_id", flat=True))
    recent.update(ServiceRecord.objects.filter(
        family_id__in=family_ids, verified=True,
        service_date__gte=today - timedelta(
            days=AUTO_RECENT_SERVICE_DAYS),
        service_date__lte=today).values_list("family_id", flat=True))
    # Completed cooking parties (host/join) count as served too,
    # even with no service record row.
    recent_cutoff = today - timedelta(days=AUTO_RECENT_SERVICE_DAYS)
    recent.update(
        family_id for family_id, when in
        last_successful_cooking_party_dates(
            primary.shelter.program, family_ids, today=today).items()
        if when >= recent_cutoff)
    # Frequency + cooldowns from invite history. Event date is the
    # response date, falling back to when the invite was sent for
    # rows that never recorded a response time.
    horizon = today - timedelta(days=AUTO_NO_REPLY_COOLDOWN_DAYS)
    for row in offers.filter(
            Q(responded_at__date__gt=horizon)
            | Q(responded_at__isnull=True,
                offered_at__date__gt=horizon)).values(
                    "family_id", "source", "status",
                    "terminal_reason", "offered_at", "responded_at"):
        family_id = row["family_id"]
        offered_date = timezone.localtime(row["offered_at"]).date()
        event = row["responded_at"] or row["offered_at"]
        event_date = timezone.localtime(event).date()
        if row["source"] == ShiftOffer.Source.AUTO and \
                (today - offered_date).days < AUTO_FREQUENCY_DAYS:
            frequency.add(family_id)
        if (row["status"] == ShiftOffer.Status.DECLINED
                or row["terminal_reason"] in (
                    ShiftOffer.TerminalReason.DECLINED,
                    ShiftOffer.TerminalReason.SKIPPED)) and \
                (today - event_date).days < AUTO_DECLINE_COOLDOWN_DAYS:
            decline.add(family_id)
        if (row["status"] == ShiftOffer.Status.EXPIRED
                or row["terminal_reason"]
                == ShiftOffer.TerminalReason.EXPIRED) and \
                (today - event_date).days < AUTO_NO_REPLY_COOLDOWN_DAYS:
            no_reply.add(family_id)

    def pick(family_id, relax):
        if family_id in pending:
            return "pending_invite_any_source"
        if family_id in upcoming:
            return "upcoming_signup"
        if family_id in decline:
            return "decline_cooldown"
        if family_id in no_reply:
            return "no_reply_cooldown"
        if not relax and family_id in recent:
            return "recent_service"
        if not relax and family_id in frequency:
            return "auto_frequency_cap"
        return ""

    return {family_id: (pick(family_id, False), pick(family_id, True))
            for family_id in family_ids}


def invite_ineligibility_reason(shift, family, auto=False, today=None,
                                override_terminal=False,
                                urgency_relax=False, _guard_reasons=None):
    """Why `family` cannot be invited to this Signup, or "" if it can.

    Shared by organizer invites, auto top-up and organizer
    suggestions so terminal invites are excluded everywhere.
    Anti-nagging guards apply only when auto=True (organizer
    invites stay unrestricted); urgency_relax drops only the
    recent-service/frequency guards for a <=7-day Signup whose
    strict pool cannot fill the pending target. WhatsApp opt-out
    is NOT ineligibility: the invite still lands via
    push/Home/inbox, only the WhatsApp channel is skipped.
    """
    from apps.programs.access import family_blocked
    from apps.programs.models import ProgramMembership
    from apps.shelters.models import ShelterVolunteer

    primary = primary_of(shift)
    program = primary.shelter.program
    today = today or timezone.localdate()
    if primary.date < today:
        return "signup_passed"
    if not family.is_active or not ProgramMembership.objects.filter(
            program=program, family=family,
            status=ProgramMembership.Status.ACTIVE).exists():
        return "membership_not_active"
    if family_blocked(program, family):
        return "number_blocked"
    grouped = grouped_shifts(primary)
    shelter_ids = [g.shelter_id for g in grouped]
    if ShelterVolunteer.objects.filter(
            family=family, shelter_id__in=shelter_ids,
            is_active=True, eligible=False).exists():
        return "ineligible_shelter"
    # Shelter match (Phase 5, auto + organizer): mapped picks win,
    # else closest shelter by coarse home ZIP plus its 10-mile
    # neighbors, else unrestricted. Grouped Signup matches if any
    # grouped shelter is in the serve set.
    from apps.shelters.closest import serve_shelter_ids

    serve_ids = serve_shelter_ids(program, family)
    if serve_ids is not None and not serve_ids.intersection(shelter_ids):
        return "shelter_mismatch"
    if auto:
        from apps.communications.optin import is_auto_scheduling_enabled

        if not program.auto_scheduling_enabled:
            return "program_auto_scheduling_off"
        if not is_auto_scheduling_enabled(program, family):
            return "auto_scheduling_off"
        # Anti-nagging guards (pending any source, upcoming,
        # cooldowns, recent service, frequency cap).
        guards = _guard_reasons
        if guards is None:
            guards = _auto_guard_reasons(primary, [family.id], today)
        strict_reason, urgency_reason = guards.get(
            family.id, ("", ""))
        guard_reason = urgency_reason if urgency_relax else strict_reason
        if guard_reason:
            return guard_reason
    # Reachable channel: WhatsApp allowed, or a login for
    # push/Home/inbox when WhatsApp is opted out/unknown. A
    # phone-only family WhatsApp cannot reach is never invited
    # into a pending slot nobody can answer.
    from apps.communications.optin import (
        adult_contact,
        can_send_business_message,
    )

    member, minor_only = adult_contact(family)
    if member is None:
        return ("minor_no_adult_contact" if minor_only
                else "no_adult_contact")
    allowed, wa_reason, _record = can_send_business_message(
        program, family, phone=member.phone)
    if not allowed and not family.members.filter(
            user__isnull=False).exists():
        return {"opt_in_unknown": "unknown",
                "opted_out": "opted_out"}.get(wa_reason, wa_reason)
    if not override_terminal and has_terminal_invite(family, primary):
        return "terminal_invite"
    if ShiftOffer.objects.filter(
            shift__in=grouped, family=family,
            status__in=[ShiftOffer.Status.OFFERED,
                        ShiftOffer.Status.ACCEPTED]).exists():
        return "already_invited_or_team"
    # No accepted Signup the same date (any shelter/program).
    if ShiftOffer.objects.filter(
            family=family, shift__date=primary.date,
            status__in=[ShiftOffer.Status.ACCEPTED,
                        ShiftOffer.Status.COMPLETED]).exclude(
            shift__status__in=[Shift.Status.CANCELLED]).exists():
        return "accepted_same_date"
    return ""


def test_family_ids(families):
    """Ids of test/fictional families among `families`: flagged
    is_demo, or holding only fictional phone numbers (555-01XX /
    seed 555-010-xxxx, which can never belong to a real person).
    A family with any real number, or no number at all, is not
    excluded -- no guessing from names."""
    from apps.core.utils import is_fictional_phone
    from apps.families.models import FamilyMember

    families = list(families)
    phones = {}
    for family_id, phone in (FamilyMember.objects
                             .filter(family_id__in=[f.id for f in families])
                             .exclude(phone="")
                             .values_list("family_id", "phone")):
        phones.setdefault(family_id, []).append(phone)
    return {fam.id for fam in families
            if fam.is_demo
            or (phones.get(fam.id)
                and all(is_fictional_phone(p)
                        for p in phones[fam.id]))}


def invite_candidates(shift, auto=False, today=None,
                      urgency_relax=False):
    """Eligible families for this Signup, inactive-tier first.
    Each row: {family, days_since_last_signup, never_served,
    inactive_tier, services_last_12m, last_served, auto_on,
    urgency_relaxed}. With urgency_relax (auto only), families
    blocked solely by recent-service/frequency are included and
    flagged urgency_relaxed.

    Test/fictional families (is_demo, or only fictional 555
    numbers) never appear here, so suggestions, next auto
    candidates and the daily auto top-up all skip them. An
    organizer who explicitly looks a family up can still invite
    it by id; only the candidate pool excludes them."""
    from apps.communications.optin import is_auto_scheduling_enabled

    primary = primary_of(shift)
    today = today or timezone.localdate()
    ranked = rank_families(shelter=primary.shelter, today=today)
    test_ids = test_family_ids([row["family"] for row in ranked])
    guards = (_auto_guard_reasons(
        primary, [row["family"].id for row in ranked], today)
        if auto else None)
    out = []
    for row in ranked:
        fam = row["family"]
        if fam.id in test_ids:
            continue
        if invite_ineligibility_reason(
                primary, fam, auto=auto, today=today,
                urgency_relax=urgency_relax, _guard_reasons=guards):
            continue
        strict_reason = guards.get(fam.id, ("", ""))[0] if guards else ""
        out.append({
            "family": fam,
            "days_since_last_signup": row["days_since_last_signup"],
            "never_served": row["never_served"],
            "inactive_tier": row["inactive_tier"],
            "services_last_12m": row["services_last_12m"],
            "last_served": row["last_served"],
            "auto_on": is_auto_scheduling_enabled(
                primary.shelter.program, fam),
            "urgency_relaxed": bool(
                urgency_relax
                and strict_reason in AUTO_URGENCY_RELAXABLE_REASONS),
        })
    return out


def _auto_candidates(primary, today, need):
    """Strict auto candidates, plus the urgency-relaxed second
    pass when the Signup is <=7 days away and the strict pool
    cannot fill `need` pending slots. Relaxed families keep
    inactive-first order after every strict candidate."""
    candidates = invite_candidates(primary, auto=True, today=today)
    if len(candidates) >= need or \
            not 0 <= (primary.date - today).days <= AUTO_URGENCY_DAYS:
        return candidates
    strict_ids = {c["family"].id for c in candidates}
    relaxed = [c for c in invite_candidates(
        primary, auto=True, today=today, urgency_relax=True)
        if c["family"].id not in strict_ids]
    return candidates + relaxed


def send_invite_notification(offer, reminder=False):
    """Inbox+push always; WhatsApp when eligible.

    Uses the `signup_invite` template (name, meals, shelters,
    date, elapsed-service phrase; static Open Annalakshmi URL
    button) only when configured (set once Meta approves it as
    Utility). Until then WhatsApp falls back
    to the approved offer template with offer arity/buttons,
    while the inbox keeps all three invite actions. WhatsApp
    opt-out/unknown/manual-only blocks only the WhatsApp leg.
    Deduped per invite + reminder round.
    """
    from apps.communications.optin import is_manual_only
    from apps.communications.resolution import resolve_template

    shift = primary_of(offer.shift)
    program = shift.shelter.program
    places = ", ".join(g.shelter.name for g in grouped_shifts(shift))
    meals = group_total_meals(shift)
    lead = "A gentle reminder: would" if reminder else "Would"
    ask = {
        ShiftOffer.Role.DELIVERY: "deliver for",
        ShiftOffer.Role.COOK: "host for",
        ShiftOffer.Role.CONTRIBUTOR: "contribute to",
    }.get(offer.role, "serve for")
    pick = {
        ShiftOffer.Role.DELIVERY:
            "Open the app to accept delivery, choose another "
            "date, or skip. ",
        ShiftOffer.Role.COOK:
            "Open the app to accept hosting, choose another "
            "date, or skip. ",
        ShiftOffer.Role.CONTRIBUTOR:
            "Open the app to accept as a contributor, choose "
            "another date, or skip. ",
    }.get(offer.role,
          "Open the app to pick host, contributor or delivery, "
          "choose another date, or skip. ")
    body = (
        f"Namaste {offer.family.name}! {lead} your family like to "
        f"{ask} {places} on Sunday {shift.date:%b %d} "
        f"({meals} meals)? {pick}"
        f"This invite expires in 3 days.")
    template = resolve_template(program, "signup_invite", fallback="")
    block = ""
    if offer.source == ShiftOffer.Source.AUTO and \
            is_manual_only(program, offer.family):
        block = "auto_scheduling_opt_out"
    round_key = (f"reminder{offer.reminders_sent or 0}"
                 if reminder else "initial")
    return _notify_family(
        offer.family, template, body, reference_id=offer.id,
        program=program, template_kind="signup_invite", shift=shift,
        dedupe_key=f"signup_invite:{offer.id}:{round_key}",
        whatsapp_block_reason=block)

def invite_families(shift, families, source, invited_by=None,
                    role=ShiftOffer.Role.COOK_DELIVERY, today=None,
                    override_terminal=False,
                    urgency_relax_family_ids=()):
    """Create + send invites for eligible families only.
    Returns (created_offers, skipped[{family_id, reason}]).
    urgency_relax_family_ids are auto families admitted by the
    <=7-day escape; each such invite is stamped in the Signup
    notes so the relax is auditable in invite history review."""
    primary = primary_of(shift)
    relax_ids = set(urgency_relax_family_ids or ())
    created, skipped = [], []
    for family in families:
        reason = invite_ineligibility_reason(
            primary, family,
            auto=(source == ShiftOffer.Source.AUTO), today=today,
            urgency_relax=family.id in relax_ids,
            override_terminal=bool(
                override_terminal
                and source == ShiftOffer.Source.ORGANIZER))
        offer = None
        if not reason:
            offer = create_invite(
                primary, family, role=role, source=source,
                invited_by=invited_by,
                override_terminal=bool(
                    override_terminal
                    and source == ShiftOffer.Source.ORGANIZER))
            if offer is None:
                reason = "already_invited_or_team"
        if offer is None:
            skipped.append({"family_id": str(family.id),
                            "family_name": family.name,
                            "reason": reason})
            continue
        created.append(offer)
        send_invite_notification(offer)
    relaxed_created = [o for o in created if o.family_id in relax_ids]
    if relaxed_created:
        for offer in relaxed_created:
            _append_note(
                primary, "urgency_relax",
                f"Auto invite to {offer.family.name} relaxed "
                "recent-service/frequency guard: Signup within "
                f"{AUTO_URGENCY_DAYS} days and strict pool could "
                "not fill the pending target.", None)
        primary.save(update_fields=["notes", "updated_at"])
    if created and primary.status == Shift.Status.OPEN:
        primary.status = Shift.Status.OFFERED
        primary.save(update_fields=["status", "updated_at"])
    return created, skipped


def pending_invite_count(shift, include_test=True):
    primary = primary_of(shift)
    qs = ShiftOffer.objects.filter(
        shift__in=grouped_shifts(primary),
        status=ShiftOffer.Status.OFFERED)
    if not include_test:
        # Ring 1 count for a debug-OFF viewer excludes test invites
        # (#245). Internal invite-engine callers keep the true count.
        qs = qs.exclude(family__is_demo=True)
    return qs.count()


def remind_pending_invites(shift, now=None):
    """Organizer 'remind all pending' for one Signup. Same-day
    guard: a family invited or reminded today is skipped, so the
    button cannot spam. Returns (sent, skipped)."""
    primary = primary_of(shift)
    now = now or timezone.now()
    sent = skipped = 0
    pending = (ShiftOffer.objects.filter(
        shift__in=grouped_shifts(primary),
        status=ShiftOffer.Status.OFFERED)
        .select_related("shift", "shift__shelter", "family")
        .order_by("offered_at"))
    for offer in pending:
        if offer_expires_at(offer) <= now:
            skipped += 1
            continue
        last_touch = offer.last_offer_reminder_at or offer.offered_at
        if last_touch and timezone.localtime(last_touch).date() \
                == timezone.localtime(now).date():
            skipped += 1
            continue
        try:
            send_invite_notification(offer, reminder=True)
        except Exception:
            skipped += 1
            continue
        offer.last_offer_reminder_at = now
        offer.reminders_sent = (offer.reminders_sent or 0) + 1
        offer.save(update_fields=["last_offer_reminder_at",
                                  "reminders_sent", "updated_at"])
        sent += 1
    return sent, skipped


def top_up_auto_invites(shift, today=None, dry_run=False):
    """Shelter-driven auto: top pending invites up to 3 on a future
    Signup while host OR delivery is open, from auto-ON
    inactive-first families passing the anti-nagging guards
    (urgency relax at <=7 days only when the strict pool is
    short). Both open = Any-role invites; host filled =
    Delivery-intent; delivery filled = Host-intent.
    Returns (created_offers, skipped_reasons_counter_dict)."""
    primary = primary_of(shift)
    today = today or timezone.localdate()
    skipped = {}
    intent, invite_role = auto_invite_intent(primary)
    if primary.date < today or intent is None or primary.status in (
            Shift.Status.CANCELLED, Shift.Status.COMPLETED,
            Shift.Status.WAITING_FOR_PICS,
            Shift.Status.READY_FOR_POST):
        return [], skipped
    if not primary.shelter.program.auto_scheduling_enabled:
        return [], {"program_auto_scheduling_off": 1}
    need = AUTO_PENDING_TARGET - pending_invite_count(primary)
    if need <= 0:
        return [], skipped
    candidates = _auto_candidates(primary, today, need)
    if dry_run:
        return [], {"would_offer": min(need, len(candidates))}
    chosen = candidates[:need]
    created, skipped_rows = invite_families(
        primary, [c["family"] for c in chosen],
        source=ShiftOffer.Source.AUTO, today=today, role=invite_role,
        urgency_relax_family_ids=[
            c["family"].id for c in chosen if c["urgency_relaxed"]])
    for row in skipped_rows:
        skipped[row["reason"]] = skipped.get(row["reason"], 0) + 1
    relaxed = sum(1 for o in created
                  if o.family_id in {c["family"].id for c in chosen
                                     if c["urgency_relaxed"]})
    if relaxed:
        skipped["urgency_relaxed"] = relaxed
    return created, skipped


def _invite_row(offer):
    """One invite-history row. Outcome words: pending | accepted |
    declined | skipped | expired | withdrawn | alternate."""
    from apps.core.utils import family_avatar_url

    if offer.status == ShiftOffer.Status.OFFERED:
        display = "pending"
    elif offer.status in (ShiftOffer.Status.ACCEPTED,
                          ShiftOffer.Status.COMPLETED):
        display = "accepted"
    elif offer.terminal_reason == ShiftOffer.TerminalReason.SKIPPED:
        display = "skipped"
    elif (offer.terminal_reason
            == ShiftOffer.TerminalReason.ALTERNATE_TAKEN):
        display = "alternate"
    elif offer.status == ShiftOffer.Status.DECLINED:
        display = "declined"
    elif offer.status == ShiftOffer.Status.EXPIRED:
        display = "expired"
    else:
        display = "withdrawn"
    shift = offer.shift
    primary_id = shift.primary_shift_id or shift.id
    return {
        "id": str(offer.id),
        "kind": "invite",
        "family_id": str(offer.family_id),
        "family_name": offer.family.name,
        "family_avatar_url": family_avatar_url(offer.family),
        "shift_id": str(primary_id),
        "date": shift.date.isoformat(),
        "shelter_name": shift.shelter.name,
        "status": display,
        "raw_status": offer.status,
        "role": offer.accepted_role or offer.role,
        "invited_role": offer.role,
        "accepted_role": offer.accepted_role or None,
        "source": offer.source,
        "invited_by": (offer.invited_by.name
                       if offer.invited_by_id else None),
        "offered_at": offer.offered_at.isoformat(),
        "expires_at": (offer.expires_at.isoformat()
                       if offer.expires_at else None),
        "reminders_sent": offer.reminders_sent,
        "terminal_reason": offer.terminal_reason or None,
        "responded_at": (offer.responded_at.isoformat()
                         if offer.responded_at else None),
    }


def _auto_cancel_event(shift):
    primary = primary_of(shift)
    if (not primary.cancel_reason or not primary.cancelled_at
            or primary.cancel_reason == Shift.CancelReason.SHELTER_CLOSED):
        return None
    return {
        "id": f"auto-cancel-{primary.id}",
        "kind": "auto_cancel",
        "status": "auto_cancelled",
        "cancel_reason": primary.cancel_reason,
        "cancelled_at": primary.cancelled_at.isoformat(),
        "offered_at": primary.cancelled_at.isoformat(),
        "shift_id": str(primary.id),
        "date": primary.date.isoformat(),
        "shelter_name": primary.shelter.name,
    }


def invite_status_rows(shift, include_test=True):
    """Invite history for the grouped Signup, chronological
    (oldest first), ending with the auto-cancel event when the
    Signup was auto-cancelled. Retained on cancelled Signups."""
    primary = primary_of(shift)
    offers = (ShiftOffer.objects.filter(shift__in=grouped_shifts(primary))
              .select_related("family", "invited_by", "shift",
                              "shift__shelter")
              .order_by("offered_at", "created_at"))
    if not include_test:
        offers = offers.exclude(family__is_demo=True)
    rows = [_invite_row(offer) for offer in offers]
    event = _auto_cancel_event(primary)
    if event is not None:
        rows.append(event)
    return rows


def family_invite_history_rows(family, program=None):
    """Every invite this family received (organizer view / own
    family), chronological, with each Signup's auto-cancel event
    folded in at its date. Same row shape as invite_status_rows."""
    offers = (ShiftOffer.objects.filter(family=family)
              .select_related("family", "invited_by", "shift",
                              "shift__shelter")
              .order_by("offered_at", "created_at"))
    if program is not None:
        offers = offers.filter(shift__shelter__program=program)
    rows = []
    seen_events = set()
    for offer in offers:
        rows.append(_invite_row(offer))
        primary = primary_of(offer.shift)
        if primary.id not in seen_events:
            event = _auto_cancel_event(primary)
            if event is not None:
                seen_events.add(primary.id)
                rows.append(event)
    rows.sort(key=lambda r: r["offered_at"])
    return rows


def _sync_shift_status(shift):
    if shift.is_linked:
        # Linked status mirrors the primary exactly.
        primary = primary_of(shift)
        if shift.status != primary.status:
            shift.status = primary.status
            shift.save(update_fields=["status", "updated_at"])
        return
    if shift.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED,
                        Shift.Status.WAITING_FOR_PICS,
                        Shift.Status.READY_FOR_POST):
        _propagate_status(shift)
        return
    if slot_family(shift, "cook") is not None:
        status = Shift.Status.ASSIGNED
    elif shift.offers.filter(status=ShiftOffer.Status.OFFERED).exists():
        status = Shift.Status.OFFERED
    else:
        status = Shift.Status.OPEN
    if shift.status != status:
        shift.status = status
        shift.save(update_fields=["status", "updated_at"])
    _propagate_status(shift)


def _sync_delivery_run(shift):
    if shift.is_linked:
        # One delivery run, on the primary only.
        DeliveryRun.objects.filter(
            shift=shift, status=DeliveryRun.Status.PLANNED).delete()
        return _sync_delivery_run(primary_of(shift))
    delivery = slot_family(shift, "delivery")
    run = DeliveryRun.objects.filter(shift=shift).first()
    if delivery is None:
        if run is not None and run.status == DeliveryRun.Status.PLANNED:
            run.delete()
        return None
    if run is None:
        run = DeliveryRun.objects.create(shift=shift, family=delivery)
    elif run.family_id != delivery.id:
        run.family = delivery
        run.save(update_fields=["family", "updated_at"])
    return run


# --- Nearby-shelter grouping: one primary Signup ---------------------
# When a host family (cook + delivery) is assigned a Signup, that
# shift becomes the PRIMARY. Other unassigned shelters the same date
# in the same program within 10 miles become LINKED shifts pointing
# at the primary (Shift.primary_shift): same host, meals cooked in
# one go, but lifecycle / menu / cooking party / delivery run / pics
# / thank-you post live on the primary only. Linked shifts keep
# their shelter and meals_needed, so per-shelter meals and service
# records survive. Lists show the primary only. Already-assigned
# shifts are never stolen. group_nearby=False opts out.

GROUP_RADIUS_MILES = 10.0


def haversine_miles(lat1, lon1, lat2, lon2):
    radius = 3958.8  # Earth radius, miles
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (math.sin(dphi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2)
    return 2 * radius * math.asin(math.sqrt(a))


def shelter_group_basis(shelter, other):
    """(basis, distance_miles) for grouping `other` with `shelter`.

    basis is "distance" (coordinates on both, within 10 miles),
    "city_area" (coordinates missing on either side, same city or
    area - flagged so organizers know to add coordinates), or None
    (do not group). Known distance over 10 miles never falls back
    to city/area.
    """
    if None not in (shelter.latitude, shelter.longitude,
                    other.latitude, other.longitude):
        miles = haversine_miles(shelter.latitude, shelter.longitude,
                                other.latitude, other.longitude)
        return ("distance", miles) if miles <= GROUP_RADIUS_MILES \
            else (None, miles)
    same_city = bool(shelter.city and other.city
                     and shelter.city.strip().lower()
                     == other.city.strip().lower())
    same_area = bool(shelter.area and other.area
                     and shelter.area.strip().lower()
                     == other.area.strip().lower())
    return ("city_area", None) if (same_city or same_area) else (None, None)


def primary_of(shift):
    """The primary Signup for any shift (itself when primary/solo)."""
    if shift is None or not shift.is_linked:
        return shift
    return shift.primary_sunday


def linked_shifts(shift):
    """Shifts linked to this shift's primary, shelter-name order."""
    primary = primary_of(shift)
    prefetched = getattr(primary, "_prefetched_objects_cache", {}).get(
        "linked_shifts")
    if prefetched is not None:
        return sorted(prefetched, key=lambda g: g.shelter.name)
    return list(primary.linked_shifts.select_related("shelter")
                .order_by("shelter__name"))


def grouped_shifts(shift):
    """[primary, *linked] for a grouped Signup; [shift] when solo."""
    primary = primary_of(shift)
    return [primary] + linked_shifts(primary)


def is_grouped(shift):
    return shift.is_linked or shift.linked_shifts.exists()


def group_total_meals(shift):
    return sum(g.meals_needed for g in grouped_shifts(shift))


def _group_party_title(grouped):
    names = ", ".join(g.shelter.name for g in grouped)
    return f"Cooking for {names}"[:200]


def _propagate_status(primary):
    """Copy the primary's stored status onto every linked shift, so
    DB status filters and the derived lifecycle stage agree."""
    if primary.is_linked:
        primary = primary_of(primary)
    primary.linked_shifts.exclude(status=primary.status).update(
        status=primary.status, updated_at=timezone.now())


def _primary_party(primary):
    """The primary's live cooking party (earliest non-cancelled)."""
    prefetched = getattr(primary, "_prefetched_objects_cache", {}).get(
        "parties")
    if prefetched is not None:
        parties = sorted(prefetched, key=lambda p: p.created_at)
        live = [p for p in parties
                if p.status != CookingParty.Status.CANCELLED]
        return (live or parties or [None])[0]
    return (primary.parties.exclude(
        status=CookingParty.Status.CANCELLED)
        .order_by("created_at").first()
        or primary.parties.order_by("created_at").first())


def _refresh_group(shift):
    """Keep the primary party's total/title current after link or
    detach. A primary left with no linked shifts is solo again:
    party total clears, per-shelter meals stay on each shift."""
    primary = primary_of(shift)
    grouped = grouped_shifts(primary)
    party = _primary_party(primary)
    if party is not None and party.status != CookingParty.Status.CANCELLED:
        party.total_meals = (sum(g.meals_needed for g in grouped)
                             if len(grouped) > 1 else None)
        party.title = (_group_party_title(grouped) if len(grouped) > 1
                       else f"Cooking for {primary.shelter.name}")
        party.date = primary.date
        party.save()
    return party


def _clear_host_details(shift):
    shift.host_attendees = ""
    shift.host_meal = ""
    shift.host_meals_count = None
    shift.host_submitted_at = None
    shift.host_submitted_by = None
    shift.posted_at = None
    shift.posted_by = None


def detach_shift(shift):
    """Remove one shift from its group. Returns the group's (possibly
    newly promoted) primary, or None when no group remains.

    - Linked shift detaches: primary + remaining linked keep host,
      party, delivery run, menu and pics; totals refresh.
    - Primary detaches (unassign / reassign / its shelter closes /
      delete): the first linked shift is promoted to primary and
      inherits the party, delivery run, menu, pics and host details,
      so the remaining shelters stay covered by the same host. The
      detached former primary becomes a solo Signup; the caller
      decides its offers/status.
    """
    shift = Shift.objects.select_related("shelter").get(pk=shift.pk)
    if shift.is_linked:
        primary = primary_of(shift)
        shift.primary_shift = None
        shift.group_basis = ""
        shift.menu_mode = "unset"
        shift.menu_text = ""
        _clear_host_details(shift)
        shift.save()
        shift.menu_items.clear()
        _refresh_group(primary)
        return primary
    linked = linked_shifts(shift)
    if not linked:
        return None
    promoted, rest = linked[0], linked[1:]
    party = _primary_party(shift)
    run = DeliveryRun.objects.filter(shift=shift).first()
    menu = list(shift.menu_items.all())
    promoted.primary_shift = None
    promoted.group_basis = ""
    # Host details / lifecycle already propagated; copy the
    # primary-only fields the promoted Signup now owns.
    promoted.host_attendees = shift.host_attendees
    promoted.host_meal = shift.host_meal
    promoted.host_meals_count = shift.host_meals_count
    promoted.host_submitted_at = shift.host_submitted_at
    promoted.host_submitted_by = shift.host_submitted_by
    promoted.posted_at = shift.posted_at
    promoted.posted_by = shift.posted_by
    promoted.status = shift.status
    promoted.menu_mode = shift.menu_mode
    promoted.menu_text = shift.menu_text
    promoted.supply_list = shift.supply_list
    promoted.supply_checks = shift.supply_checks
    promoted.save()
    shift.supply_claims.update(shift=promoted)
    # Contributors belong to the whole grouped Signup team (their
    # offer lives only on the primary), so they move with the
    # party to the promoted primary instead of being stranded on
    # the removed shelter.
    shift.offers.filter(
        role=ShiftOffer.Role.CONTRIBUTOR,
        status__in=[ShiftOffer.Status.OFFERED,
                    ShiftOffer.Status.ACCEPTED]).update(shift=promoted)
    shift.applications.filter(
        role=ShiftOffer.Role.CONTRIBUTOR,
        status=ShiftApplication.Status.APPROVED).update(shift=promoted)
    for other in rest:
        other.primary_shift = promoted
        other.save(update_fields=["primary_shift", "updated_at"])
    if menu:
        promoted.menu_items.set(menu)
    shift.photos.update(shift=promoted)
    if party is not None:
        party.shift = promoted
        party.save(update_fields=["shift", "updated_at"])
    if run is not None:
        run.shift = promoted
        run.save(update_fields=["shift", "updated_at"])
    _clear_host_details(shift)
    shift.menu_mode = "unset"
    shift.menu_text = ""
    shift.supply_list = []
    shift.supply_checks = {}
    shift.save()
    shift.menu_items.clear()
    _refresh_group(promoted)
    _propagate_status(promoted)
    return promoted


def _dissolve_group(primary):
    """Unlink every linked shift (host cancel / no-show: the whole
    grouped Signup ends, each shelter is a solo Signup again)."""
    primary = primary_of(primary)
    linked = linked_shifts(primary)
    for other in linked:
        other.primary_shift = None
        other.group_basis = ""
        other.menu_mode = "unset"
        other.menu_text = ""
        _clear_host_details(other)
        other.save()
        other.menu_items.clear()
    return linked


def _notify_organizers_unlinked(primary, unlinked, host, meals_removed,
                                previous_total, new_total, actor=None,
                                promoted=None):
    """Tell the program's organizers a removed shelter needs a family
    again (organizer_alert: inbox+push, WhatsApp when configured),
    deduped, never the actor. Returns how many were notified."""
    program = primary.shelter.program
    shelters = [unlinked.shelter, primary.shelter]
    if promoted is not None:
        shelters.append(promoted.shelter)
    host_name = host.name if host else "The host family"
    if promoted is not None:
        body = (
            f"Update: {host_name} removed {unlinked.shelter.name} "
            f"({meals_removed} meals) from the grouped Signup on "
            f"{primary.date:%b %d}, so {unlinked.shelter.name} now "
            f"needs a family. The remaining shelters stay grouped "
            f"together on one Signup. The grouped total drops "
            f"from {previous_total} to {new_total} meals; the rest "
            f"of the Signup is unchanged.")
    else:
        body = (
            f"Update: {host_name} unlinked {unlinked.shelter.name} "
            f"({meals_removed} meals) from the grouped Signup on "
            f"{primary.date:%b %d} at {primary.shelter.name}, so "
            f"{unlinked.shelter.name} now needs a family. The grouped "
            f"total drops from {previous_total} to {new_total} meals; "
            f"the rest of the Signup is unchanged.")
    return notify_organizers(
        program, body, actor=actor, shelters=shelters,
        reference_type="shift_unlinked", reference_id=unlinked.id)

@transaction.atomic
def unlink_linked_shift(shift, actor=None, note=""):
    """Host (or organizer) removes ONE shelter from a grouped Signup,
    e.g. the host cannot cook that much. Returns a summary. The
    shelter may be a linked one, or the primary itself.

    The removed Signup returns to Needs a family (unassigned): its
    host offer (and any separate delivery offer on it) is cancelled,
    stale replacement requests close, and it keeps only its shelter
    and meals_needed. When the primary is removed, the first linked
    Signup is promoted to primary and inherits the party, delivery
    run, menu, pics and host details (see detach_shift); the
    remaining linked shelters are unchanged apart from pointing at
    the promoted primary. The party total/title refresh to the
    smaller group (solo again clears the party total).
    Delivery/service records adjust: a stray run on the removed
    linked shift is removed, the group run stays with the (possibly
    promoted) primary (a preset meals_delivered drops by the removed
    meals), cook-delivery service records for the removed shelter are
    removed, and cook-together guest/host service meals drop by the
    removed meals. Organizers are notified; when an organizer (not
    the host) removes, the host family is told too. Refused for a
    solo Signup and once the Signup is delivered/past the confirmed
    stage: history (pics, post, service credit) is never rewritten.
    """
    shift = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    was_primary = not shift.is_linked
    if was_primary and not shift.linked_shifts.exists():
        raise ValueError(
            "Only a shelter in a grouped Signup can be removed from "
            "it. This Signup is not grouped with another shelter.")
    primary = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(
            pk=shift.pk if was_primary else shift.primary_shift_id)
    if primary.status in (Shift.Status.WAITING_FOR_PICS,
                          Shift.Status.READY_FOR_POST,
                          Shift.Status.COMPLETED,
                          Shift.Status.CANCELLED):
        raise ValueError(
            "This grouped Signup is already delivered or finished, "
            "so a shelter can no longer be removed from it.")
    if primary.date < timezone.localdate():
        raise ValueError(
            "That Signup has passed, so a shelter can no longer be "
            "removed from it. Record a host cancel / no-show instead.")
    run = DeliveryRun.objects.filter(shift=primary).first()
    if run is not None and run.status in (
            DeliveryRun.Status.DELIVERED, DeliveryRun.Status.CONFIRMED):
        raise ValueError(
            "Delivery is already recorded for this grouped Signup, "
            "so a shelter can no longer be removed from it.")
    grouped_before = grouped_shifts(primary)
    previous_total = sum(g.meals_needed for g in grouped_before)
    meals_removed = shift.meals_needed
    new_total = previous_total - meals_removed
    host = slot_family(primary, "cook")
    delivery = slot_family(primary, "delivery")
    party = _primary_party(primary)
    # Removing the primary promotes the first linked Signup (the
    # same one detach_shift promotes: shelter-name order).
    promoted = linked_shifts(primary)[0] if was_primary else None

    # Cancel the unlinked Signup's live offers: the host offer (and a
    # separate delivery family's, so it truly needs a family again).
    # A distinct delivery family is told; the host is told below only
    # when someone else unlinked.
    for offer in shift.offers.filter(status__in=[
            ShiftOffer.Status.OFFERED, ShiftOffer.Status.ACCEPTED]):
        if was_primary and offer.role == ShiftOffer.Role.CONTRIBUTOR:
            continue  # team contributor moves to promoted primary
        offer.status = ShiftOffer.Status.CANCELLED
        offer.responded_at = timezone.now()
        offer.replacement_requested_at = None
        offer.save(update_fields=[
            "status", "responded_at", "replacement_requested_at",
            "updated_at"])
        # Host/delivery keep serving the remaining group when the
        # primary goes (their offers live on the promoted/linked
        # Signups too), so only other families are told here; the
        # host is told below when someone else removed.
        stays = {f.id for f in (host, delivery) if f is not None}
        if offer.family_id not in stays or (
                not was_primary
                and (host is None or offer.family_id != host.id)):
            _notify_family(
                offer.family, "",
                f"Update: {shift.shelter.name} on {shift.date:%b %d} "
                f"was unlinked from the grouped Signup and now needs "
                f"a family, so your family is no longer assigned to "
                f"it. Thank you for being willing to serve.",
                reference_id=shift.id, program=primary.shelter.program,
                template_kind="signup_update", shift=shift,
                reference_type="shift_unlinked")
    shift.replacement_requests.filter(status__in=[
        ReplacementRequest.Status.OPEN,
        ReplacementRequest.Status.CLAIMED]).update(
        status=ReplacementRequest.Status.CANCELLED)
    # Delivery records: no run belongs on the unlinked Signup; the
    # primary run carries on for the remaining shelters.
    if was_primary:
        if run is not None and promoted is not None:
            DeliveryRun.objects.filter(shift=promoted).exclude(
                status__in=[DeliveryRun.Status.DELIVERED,
                            DeliveryRun.Status.CONFIRMED]).delete()
    else:
        DeliveryRun.objects.filter(shift=shift).exclude(
            status__in=[DeliveryRun.Status.DELIVERED,
                        DeliveryRun.Status.CONFIRMED]).delete()
    if run is not None and run.meals_delivered:
        run.meals_delivered = max(0, run.meals_delivered - meals_removed)
        run.save(update_fields=["meals_delivered", "updated_at"])
    # Service records: no cook-delivery credit for a shelter the host
    # will not serve; cook-together guest/host meals shrink with the
    # group total.
    ServiceRecord.objects.filter(
        shift=shift, kind=ServiceRecord.Kind.COOK_DELIVERY).delete()
    if party is not None:
        for record in party.service_records.filter(kind__in=[
                ServiceRecord.Kind.COOKING_PARTY_JOIN,
                ServiceRecord.Kind.COOKING_PARTY_HOST]):
            record.meals_served = max(
                0, record.meals_served - meals_removed)
            record.save(update_fields=["meals_served", "updated_at"])

    # detach_shift promotes the first linked Signup (party, run,
    # menu, pics, host details move with it) when the primary goes,
    # and refreshes the party total/title either way.
    new_primary = detach_shift(shift) or primary
    new_primary.refresh_from_db()
    shift.refresh_from_db()
    shift.status = Shift.Status.OPEN
    if was_primary:
        default_note = (
            f"Removed from the grouped Signup "
            f"({meals_removed} meals removed; the remaining "
            f"shelters stay grouped together, new total "
            f"{new_total}).")
    else:
        default_note = (
            f"Unlinked from the grouped Signup at "
            f"{primary.shelter.name} ({meals_removed} meals "
            f"removed; new total {new_total}).")
    _append_note(shift, "unlinked", note or default_note, actor)
    shift.save(update_fields=["status", "notes", "updated_at"])
    remaining = linked_shifts(new_primary)
    party = _primary_party(new_primary)

    organizers_notified = _notify_organizers_unlinked(
        new_primary, shift, host, meals_removed, previous_total,
        new_total, actor=actor,
        promoted=new_primary if was_primary else None)
    # An organizer unlinking shrinks the host's cook: tell the host.
    # The host unlinking themselves needs no echo.
    actor_family = None
    if actor is not None:
        from apps.core.permissions import get_user_family

        actor_family = get_user_family(actor)
    if host is not None and (actor_family is None
                             or actor_family.id != host.id):
        if was_primary:
            host_body = (
                f"Update: {shift.shelter.name} ({meals_removed} "
                f"meals) was removed from your grouped Signup on "
                f"{primary.date:%b %d}, so you now cook {new_total} "
                f"meals in total for the remaining grouped shelters. "
                f"{shift.shelter.name} will be offered to another "
                f"family. Thank you for serving.")
        else:
            host_body = (
                f"Update: {shift.shelter.name} ({meals_removed} "
                f"meals) was unlinked from your grouped Signup on "
                f"{primary.date:%b %d}, so you now cook {new_total} "
                f"meals in total. {shift.shelter.name} will be "
                f"offered to another family. Thank you for serving.")
        _notify_family(
            host, "", host_body,
            reference_id=new_primary.id,
            program=primary.shelter.program,
            template_kind="signup_update", shift=new_primary,
            reference_type="shift_unlinked")
    from . import feed

    feed.emit_shelter_unlinked(shift, new_primary, actor=actor,
                               host=host)
    try:
        auto_created, _auto_skipped = top_up_auto_invites(shift)
        auto_invites_started = len(auto_created)
    except Exception:
        logger.exception("auto top-up after unlink failed")
        auto_invites_started = 0
    return {
        "unlinked_shift_id": str(shift.id),
        "unlinked_shelter_id": str(shift.shelter_id),
        "unlinked_shelter_name": shift.shelter.name,
        "removed_shift_id": str(shift.id),
        "removed_shelter_name": shift.shelter.name,
        "was_primary": was_primary,
        "promoted_shift_id": (str(new_primary.id)
                              if was_primary else None),
        "promoted_shelter_name": (new_primary.shelter.name
                                  if was_primary else None),
        "primary_shift_id": str(new_primary.id),
        "primary_shelter_name": new_primary.shelter.name,
        "date": primary.date.isoformat(),
        "meals_removed": meals_removed,
        "previous_total_meals": previous_total,
        "new_total_meals": new_total,
        "total_meals": new_total,
        "party_total_meals": party.total_meals if party else None,
        "remaining_linked_shift_ids": [str(g.id) for g in remaining],
        "status": shift.status,
        "lifecycle_stage": shift.lifecycle_stage,
        "lifecycle_label": shift.lifecycle_label,
        "host_family_name": host.name if host else None,
        "delivery_family_name": delivery.name if delivery else None,
        "organizers_notified": organizers_notified,
        "auto_invites_started": auto_invites_started,
    }


def group_summary_text(shift):
    """One-line group note for host messages ('' when solo)."""
    grouped = grouped_shifts(shift)
    if len(grouped) < 2:
        return ""
    names = ", ".join(g.shelter.name for g in grouped)
    return (f" Nearby shelters are grouped with this Signup ({names}): "
            f"cook {sum(g.meals_needed for g in grouped)} meals in one "
            f"go, one grouped Signup, delivery pickup from your place.")


def parse_group_nearby(data, default=True):
    """group_nearby flag from an assign request body (opt-out)."""
    if not data or "group_nearby" not in data:
        return default
    value = data.get("group_nearby")
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "off", "")
    return bool(value)


def _nearby_group_candidates(primary, family=None, for_update=False):
    """[(shift, basis, distance_miles)] that grouping would link to
    this primary Signup, shelter-name order: same date/program,
    active shelter, still unassigned (open/offered, no accepted or
    completed offer), not already grouped (neither linked nor a
    primary with linked shifts), and nearby by distance or the
    city/area fallback. Shared by group_nearby_shifts and the
    coordinator preview so the two can never drift apart.

    family=None is the family-independent preview: the one
    family-specific grouping rule (never re-offer a shelter the
    host family already declined) is skipped, because no host has
    been picked yet at preview time."""
    qs = Shift.objects.select_related("shelter")
    if for_update:
        # of=("self",): the offers/linked filters outer-join, and
        # Postgres rejects FOR UPDATE on the nullable side of an
        # outer join (SQLite ignores it, so tests alone miss this).
        qs = qs.select_for_update(of=("self",))
    candidates = (qs.filter(date=primary.date,
                            shelter__program=primary.shelter.program,
                            shelter__is_active=True,
                            status__in=[Shift.Status.OPEN,
                                        Shift.Status.OFFERED],
                            primary_shift__isnull=True,
                            linked_shifts__isnull=True)
                  .exclude(pk=primary.pk)
                  .exclude(offers__status__in=[
                      ShiftOffer.Status.ACCEPTED,
                      ShiftOffer.Status.COMPLETED])
                  .order_by("shelter__name"))
    if family is not None:
        candidates = candidates.exclude(
            offers__family=family,
            offers__status=ShiftOffer.Status.DECLINED)
    nearby, seen = [], set()
    for candidate in candidates:
        if candidate.pk in seen:  # offer joins can duplicate rows
            continue
        seen.add(candidate.pk)
        basis, miles = shelter_group_basis(primary.shelter,
                                           candidate.shelter)
        if basis:
            nearby.append((candidate, basis, miles))
    return nearby


def nearby_group_preview(shift):
    """What assigning a cook + delivery host to this Signup would
    group together, for the coordinator shift detail: the current
    primary, shelters already linked to it, and the unassigned
    nearby candidates grouping would add (same candidate logic as
    group_nearby_shifts, family-independent). Read-only: nothing is
    linked, offered, or notified."""
    primary = primary_of(Shift.objects.select_related(
        "shelter", "shelter__program").get(pk=shift.pk))

    def entry(grouped_shift, basis, miles, already_grouped):
        shelter = grouped_shift.shelter
        return {
            "shift_id": str(grouped_shift.id),
            "shelter_id": str(grouped_shift.shelter_id),
            "name": shelter.name,
            "address": shelter.address,
            "notes": shelter.notes,
            "city": shelter.city,
            "area": shelter.area,
            "meals_needed": grouped_shift.meals_needed,
            "distance_miles": (round(miles, 1)
                               if miles is not None else None),
            "basis": basis,
            "is_primary": grouped_shift.pk == primary.pk,
            "already_grouped": already_grouped,
        }

    shelters = []
    for grouped_shift in grouped_shifts(primary):
        if grouped_shift.pk == primary.pk:
            shelters.append(entry(grouped_shift, "primary", 0.0, True))
        else:
            basis, miles = shelter_group_basis(
                primary.shelter, grouped_shift.shelter)
            shelters.append(entry(
                grouped_shift,
                grouped_shift.group_basis or basis or "city_area",
                miles, True))
    added_meals = 0
    for candidate, basis, miles in _nearby_group_candidates(primary):
        shelters.append(entry(candidate, basis, miles, False))
        added_meals += candidate.meals_needed
    return {
        "shelters": shelters,
        "shelter_count": len(shelters),
        "total_meals": sum(s["meals_needed"] for s in shelters),
        "added_meals": added_meals,
    }


@transaction.atomic
def group_nearby_shifts(primary, family, actor=None, notify=True):
    """Link same-date nearby unassigned shelters to the primary
    Signup when the first team member joins (any role). Pending
    invites on linked shelters migrate to the primary and stay
    live; host/delivery assignments mirror onto linked shifts for
    per-shelter service records. Returns newly linked shifts."""
    primary = primary_of(Shift.objects.select_related(
        "shelter", "shelter__program").get(pk=primary.pk))
    nearby = _nearby_group_candidates(
        primary, family=family, for_update=True)
    if not nearby:
        return []
    _sync_party(primary)
    _sync_delivery_run(primary)
    cook = slot_family(primary, "cook")
    delivery = slot_family(primary, "delivery")
    linked = []
    for candidate, basis, _miles in nearby:
        candidate.primary_shift = primary
        candidate.group_basis = basis
        candidate.menu_mode = "unset"
        candidate.menu_text = ""
        _clear_host_details(candidate)
        candidate.save()
        candidate.menu_items.clear()
        candidate.photos.update(shift=primary)
        for party in candidate.parties.exclude(
                status=CookingParty.Status.CANCELLED):
            party.join_requests.filter(
                status__in=["pending", "accepted"]).update(
                status=JoinRequest.Status.CANCELLED)
            party.status = CookingParty.Status.CANCELLED
            party.save(update_fields=["status", "updated_at"])
        DeliveryRun.objects.filter(
            shift=candidate, status=DeliveryRun.Status.PLANNED).delete()
        # Pending invites survive clubbing: move to primary unless
        # that family already has a live invite/team place there
        # (duplicate closes without terminal reason, so it never
        # counts as a decline) or already ended an invite for the
        # primary Signup (never re-invite).
        for offer in list(candidate.offers.filter(
                status=ShiftOffer.Status.OFFERED)):
            live_primary = ShiftOffer.objects.filter(
                shift=primary, family=offer.family,
                status__in=[ShiftOffer.Status.OFFERED,
                            ShiftOffer.Status.ACCEPTED]).exists()
            if live_primary or has_terminal_invite(offer.family, primary):
                offer.status = ShiftOffer.Status.CANCELLED
                offer.responded_at = timezone.now()
                offer.save(update_fields=["status", "responded_at",
                                          "updated_at"])
                continue
            offer.shift = primary
            offer.expires_at = offer.expires_at or invite_expires_at(primary)
            offer.save(update_fields=["shift", "expires_at", "updated_at"])
            if notify and offer.family_id != family.id:
                _notify_family(
                    offer.family, "",
                    f"Update: {candidate.shelter.name} on "
                    f"{candidate.date:%b %d} is now grouped with "
                    f"{primary.shelter.name}. Your invite is still "
                    "open; you can accept a role or skip.",
                    reference_id=offer.id,
                    program=primary.shelter.program,
                    template_kind="signup_update", shift=primary)
        if cook is not None:
            cook_role = (ShiftOffer.Role.COOK_DELIVERY
                         if delivery is not None and delivery.id == cook.id
                         else ShiftOffer.Role.COOK)
            _assign_family(candidate, cook, cook_role,
                           actor=actor, notify=False)
            if delivery is not None and delivery.id != cook.id:
                _assign_family(candidate, delivery,
                               ShiftOffer.Role.DELIVERY,
                               actor=actor, notify=False)
        elif delivery is not None:
            _assign_family(candidate, delivery,
                           ShiftOffer.Role.DELIVERY,
                           actor=actor, notify=False)
        linked.append(candidate)
    _refresh_group(primary)
    _propagate_status(primary)
    if notify:
        _notify_family(
            family, "",
            "Nearby shelters grouped with your Signup:"
            + group_summary_text(primary),
            reference_id=primary.id, program=primary.shelter.program,
            template_kind="signup_update", shift=primary)
    from . import feed

    feed.emit_shelter_linked(primary, linked, family=family,
                             actor=actor)
    return linked


RELINK_CANCEL_REASON = "shelter_relinked"


def _candidate_has_role_assignment(candidate):
    return (
        candidate.offers.filter(status__in=[
            ShiftOffer.Status.ACCEPTED,
            ShiftOffer.Status.COMPLETED]).exists()
        or candidate.applications.filter(
            status=ShiftApplication.Status.APPROVED).exists()
        or candidate.replacement_requests.filter(
            status=ReplacementRequest.Status.CLAIMED).exists())


def addable_shelters(shift):
    """Any same-date unassigned shelter with zero role assignments.
    Pending invites do not hide it; any assigned role does."""
    primary = primary_of(shift)
    if (primary.date < timezone.localdate()
            or primary.status in (
                Shift.Status.WAITING_FOR_PICS,
                Shift.Status.READY_FOR_POST,
                Shift.Status.COMPLETED,
                Shift.Status.CANCELLED)):
        return []
    candidates = (Shift.objects.select_related("shelter")
                  .filter(date=primary.date,
                          shelter__program=primary.shelter.program,
                          shelter__is_active=True,
                          status__in=[Shift.Status.OPEN,
                                      Shift.Status.OFFERED],
                          primary_shift__isnull=True,
                          linked_shifts__isnull=True)
                  .exclude(pk__in=[g.pk for g in grouped_shifts(primary)])
                  .order_by("shelter__name"))
    rows = []
    for candidate in candidates:
        if _candidate_has_role_assignment(candidate):
            continue
        rows.append({
            "shift_id": str(candidate.id),
            "shelter_id": str(candidate.shelter_id),
            "shelter_name": candidate.shelter.name,
            "name": candidate.shelter.name,
            "meals_needed": candidate.meals_needed,
            "pending_invites": candidate.offers.filter(
                status=ShiftOffer.Status.OFFERED).count(),
        })
    return rows


@transaction.atomic
def link_shift(shift, candidate_id, actor=None):
    primary = primary_of(Shift.objects.select_for_update(of=("self",))
                         .select_related("shelter", "shelter__program")
                         .get(pk=shift.pk))
    # Lock primary row itself too (primary_of may return another row).
    primary = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=primary.pk)
    try:
        candidate = (Shift.objects.select_for_update()
                     .select_related("shelter", "shelter__program")
                     .get(pk=candidate_id))
    except (Shift.DoesNotExist, ValueError, TypeError):
        raise ValueError(
            "That shelter Signup is no longer available to add.") from None
    if (primary.date < timezone.localdate()
            or primary.status in (
                Shift.Status.WAITING_FOR_PICS,
                Shift.Status.READY_FOR_POST,
                Shift.Status.COMPLETED,
                Shift.Status.CANCELLED)):
        raise ValueError("This Signup can no longer add a shelter.")
    if (candidate.date != primary.date
            or candidate.shelter.program_id != primary.shelter.program_id
            or not candidate.shelter.is_active
            or candidate.status not in (Shift.Status.OPEN,
                                        Shift.Status.OFFERED)
            or candidate.primary_shift_id is not None
            or candidate.linked_shifts.exists()
            or candidate.pk in [g.pk for g in grouped_shifts(primary)]
            or _candidate_has_role_assignment(candidate)):
        raise ValueError(
            "That shelter now has a role assigned or is no longer "
            "available to add.")
    previous_total = sum(g.meals_needed for g in grouped_shifts(primary))
    cook = slot_family(primary, "cook")
    delivery = slot_family(primary, "delivery")
    pending = list(candidate.offers.select_related("family").filter(
        status=ShiftOffer.Status.OFFERED))
    for offer in pending:
        offer.status = ShiftOffer.Status.CANCELLED
        offer.responded_at = timezone.now()
        offer.decline_reason = RELINK_CANCEL_REASON
        offer.replacement_requested_at = None
        offer.save(update_fields=[
            "status", "responded_at", "decline_reason",
            "replacement_requested_at", "updated_at"])
        _notify_family(
            offer.family, "",
            f"Update: your invite for {candidate.shelter.name} on "
            f"{candidate.date:%b %d} was cancelled because "
            f"{candidate.shelter.name} was added to another "
            "family's grouped Signup for the same date. "
            "Thank you for being willing to serve.",
            reference_id=candidate.id,
            program=primary.shelter.program,
            template_kind="signup_update", shift=candidate,
            reference_type="shift_relinked")
    candidate.primary_shift = primary
    candidate.group_basis = "manual_add"
    candidate.menu_mode = "unset"
    candidate.menu_text = ""
    _clear_host_details(candidate)
    candidate.save()
    candidate.menu_items.clear()
    candidate.photos.update(shift=primary)
    for party in candidate.parties.exclude(
            status=CookingParty.Status.CANCELLED):
        party.join_requests.filter(
            status__in=["pending", "accepted"]).update(
            status=JoinRequest.Status.CANCELLED)
        party.status = CookingParty.Status.CANCELLED
        party.save(update_fields=["status", "updated_at"])
    DeliveryRun.objects.filter(
        shift=candidate, status=DeliveryRun.Status.PLANNED).delete()
    _sync_party(primary)
    _sync_delivery_run(primary)
    if cook is not None:
        role = (ShiftOffer.Role.COOK_DELIVERY
                if delivery is not None and delivery.id == cook.id
                else ShiftOffer.Role.COOK)
        _assign_family(candidate, cook, role, actor=actor, notify=False)
        if delivery is not None and delivery.id != cook.id:
            _assign_family(candidate, delivery,
                           ShiftOffer.Role.DELIVERY,
                           actor=actor, notify=False)
    elif delivery is not None:
        _assign_family(candidate, delivery, ShiftOffer.Role.DELIVERY,
                       actor=actor, notify=False)
    _refresh_group(primary)
    _propagate_status(primary)
    new_total = previous_total + candidate.meals_needed
    organizers_notified = notify_organizers(
        primary.shelter.program,
        f"Update: {candidate.shelter.name} "
        f"({candidate.meals_needed} meals) was added to the "
        f"grouped Signup on {primary.date:%b %d} at "
        f"{primary.shelter.name}. New total {new_total} meals. "
        f"{len(pending)} pending invite(s) for "
        f"{candidate.shelter.name} were cancelled.",
        actor=actor, shelters=[candidate.shelter, primary.shelter],
        reference_type="shift_relinked", reference_id=candidate.id)
    actor_family = None
    if actor is not None:
        from apps.core.permissions import get_user_family
        actor_family = get_user_family(actor)
    if cook is not None and (actor_family is None
                             or actor_family.id != cook.id):
        _notify_family(
            cook, "",
            f"Update: {candidate.shelter.name} "
            f"({candidate.meals_needed} meals) was added to your "
            f"grouped Signup on {primary.date:%b %d}. "
            f"New total to cook: {new_total} meals.",
            reference_id=primary.id, program=primary.shelter.program,
            template_kind="signup_update", shift=primary,
            reference_type="shift_relinked")
    from . import feed
    feed.emit_shelter_linked(primary, [candidate], family=cook,
                             actor=actor)
    return {
        "linked_shift_id": str(candidate.id),
        "linked_shelter_id": str(candidate.shelter_id),
        "linked_shelter_name": candidate.shelter.name,
        "primary_shift_id": str(primary.id),
        "previous_total_meals": previous_total,
        "new_total_meals": new_total,
        "total_meals": new_total,
        "cancelled_invites": len(pending),
        "organizers_notified": organizers_notified,
    }


DEFAULT_MENU_NAMES = ("Rajma Masala", "Jeera Rice", "Mixed Vegetable Sabzi")


def ensure_default_menu(primary):
    """When a cook is confirmed and no menu is chosen yet, assign a
    sensible default so the host starts from something real: the
    shelter's own selection first, else Rajma + Jeera Rice + Mixed
    Vegetable Sabzi from the shared library. Never overwrites a
    menu the host/organizer already chose; host can change it any
    time before the Signup.

    Phase 3: only after the host chooses menu_mode=in_app. While
    unset or outside_app, no menu is auto-assigned."""
    if primary.menu_mode != "in_app":
        return list(primary.menu_items.all())
    if primary.menu_items.exists():
        return list(primary.menu_items.all())
    from .models import MenuItem, ShelterMenuSelection

    items = [sel.menu_item for sel in ShelterMenuSelection.objects
             .filter(shelter=primary.shelter, is_active=True)
             .select_related("menu_item").order_by("sort_order")]
    if not items:
        by_name = {m.name: m for m in MenuItem.objects.filter(
            name__in=DEFAULT_MENU_NAMES, is_active=True)}
        items = [by_name[n] for n in DEFAULT_MENU_NAMES if n in by_name]
    if items:
        primary.menu_items.set(items)
        from . import feed

        feed.emit_menu(primary, before_names=[],
                       before_mode="in_app")
    return items


def _scaled_line(line, batches):
    """Scale the first quantity in a recipe line by batches:
    'Rajma (kidney beans) 4 kg' x3 -> 'Rajma (kidney beans) 12 kg'.
    Lines without a quantity pass through unchanged."""
    import re as _re

    def repl(m):
        value = float(m.group(1)) * batches
        text = f"{value:.1f}".rstrip("0").rstrip(".")
        return text
    return _re.sub(r"(\d+(?:\.\d+)?)", repl, line, count=1)


def supplies_checklist(primary):
    """Scaled ingredients + supplies for the grouped total meals,
    one checkable line each, with persisted checkoff state.
    Empty unless the host chose menu_mode=in_app (Phase 3). Each
    line carries its live supply claims, first-come order."""
    import math

    if primary.menu_mode != "in_app" and not primary.supply_list:
        return []
    claims_by_key = {}
    for row in supply_claim_rows(primary):
        claims_by_key.setdefault(row["line_key"], []).append(row)
    lines = []
    for raw in primary.supply_list or []:
        label = str(raw).strip()
        if label:
            key = f"custom:{label}"
            lines.append({"key": key, "menu_item": "Host supplies",
                          "kind": "custom", "label": label,
                          "batches": 1, "total_meals": 0,
                          "checked": bool((primary.supply_checks or {}).get(key)),
                          "claims": claims_by_key.get(key, [])})
    grouped = grouped_shifts(primary)
    total_meals = sum(g.meals_needed for g in grouped)
    checks = primary.supply_checks or {}
    for item in primary.menu_items.all():
        batches = max(1, math.ceil(total_meals / (item.serves or 50)))
        for kind, text in (("ingredient", item.ingredients),
                           ("supply", item.supplies)):
            for raw in (text or "").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                key = f"{item.id}:{kind}:{raw}"
                lines.append({
                    "key": key, "menu_item": item.name, "kind": kind,
                    "label": _scaled_line(raw, batches),
                    "batches": batches, "total_meals": total_meals,
                    "checked": bool(checks.get(key)),
                    "claims": claims_by_key.get(key, []),
                })
    # Packing for delivery, scaled to grouped meals + shelter count.
    shelters = len(grouped)
    trays = max(1, math.ceil(total_meals / 25))
    packing = [
        ("foil-trays", f"Foil trays {trays}"),
        ("foil-tray-covers", f"Foil tray covers {trays}"),
        ("bento-boxes", f"Bento boxes {total_meals}"),
        ("serving-spoons", f"Serving spoons {2 * shelters}"),
        ("gloves", f"Gloves (pairs) {max(4, math.ceil(total_meals / 25))}"),
        ("labels", f"Labels {total_meals}"),
        ("marker", "Marker 1"),
        ("transport", f"Transport bags/boxes {trays}"),
        ("napkins", f"Napkins {total_meals} (if shelter needs)"),
        ("utensils", f"Utensils {total_meals} (if shelter needs)"),
    ]
    for slug, label in packing:
        key = f"packing:{slug}"
        lines.append({
            "key": key, "menu_item": "Packing", "kind": "packing",
            "label": label, "batches": trays,
            "total_meals": total_meals,
            "checked": bool(checks.get(key)),
            "claims": claims_by_key.get(key, []),
        })
    return lines


def _sync_party(shift):
    """Ensure ONE cooking party, on the primary Signup, hosted by the
    cook family. Its address is the single delivery pickup (host
    family's place) and total_meals is primary + linked meals.
    Guests joining cook for every shelter in the group."""
    primary = primary_of(shift)
    cook = slot_family(primary, "cook")
    party = _primary_party(primary)
    grouped = grouped_shifts(primary)
    grouped_flag = len(grouped) > 1
    if cook is None:
        if party is not None and party.status == CookingParty.Status.OPEN:
            party.status = CookingParty.Status.CANCELLED
            party.save(update_fields=["status", "updated_at"])
            party.join_requests.filter(status="pending").update(
                status="cancelled")
        return None
    ensure_default_menu(primary)
    if party is None or party.status == CookingParty.Status.CANCELLED:
        if party is not None and party.host_family_id == cook.id:
            party.status = CookingParty.Status.OPEN
            party.save(update_fields=["status", "updated_at"])
        else:
            party = CookingParty.objects.create(
                host_family=cook, program=primary.shelter.program,
                shift=primary,
                total_meals=(sum(g.meals_needed for g in grouped)
                             if grouped_flag else None),
                title=(_group_party_title(grouped) if grouped_flag
                       else f"Cooking for {primary.shelter.name}"),
                date=primary.date, start_time=primary.start_time,
                address=cook.home_address if grouped_flag else "",
                notes="Auto-created from the shift assignment; host can edit.")
        items = list(primary.menu_items.all())
        if not items:
            from .models import ShelterMenuSelection

            items = [sel.menu_item for sel in ShelterMenuSelection.objects
                     .filter(shelter=primary.shelter, is_active=True)
                     .select_related("menu_item")]
        if items:
            party.menu_items.set(items)
    if list(primary.menu_items.all()):
        # Primary Signup menu is source of truth; invite card follows.
        party.menu_items.set(primary.menu_items.all())
    if party.host_family_id != cook.id:
        # New host: never carry the old host's private address over.
        party.host_family = cook
        party.address = cook.home_address if grouped_flag else ""
        party.date = primary.date
        if party.status == CookingParty.Status.CANCELLED:
            party.status = CookingParty.Status.OPEN
    party.shift = primary
    party.total_meals = (sum(g.meals_needed for g in grouped)
                         if grouped_flag else None)
    party.title = (_group_party_title(grouped) if grouped_flag
                   else f"Cooking for {primary.shelter.name}")
    if grouped_flag:
        if not party.address:
            party.address = cook.home_address
        if party.status == CookingParty.Status.CANCELLED:
            party.status = CookingParty.Status.OPEN
    party.save()
    return party


@transaction.atomic
def _assign_family(shift, family, role, actor=None, notify=True,
                   source=None):
    """Assign/reassign a slot to a family. Returns the accepted offer.

    Overlapping accepted offers of other families are cancelled (and
    notified): this is the coordinator reassign path. Same-family
    cook + delivery merges into one cook_delivery offer.
    """
    if role not in ShiftOffer.Role.values:
        raise ValueError(f"role must be one of {ShiftOffer.Role.values}")
    shift = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    if shift.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED,
                        Shift.Status.WAITING_FOR_PICS,
                        Shift.Status.READY_FOR_POST):
        raise ValueError("This Signup is already past the confirmed stage.")
    if role == ShiftOffer.Role.CONTRIBUTOR:
        existing_team = [o for o in accepted_offers(primary_of(shift))
                         if o.family_id == family.id]
        if existing_team:
            return existing_team[0]
    displaced = []
    for offer in accepted_offers(shift):
        if offer.status == ShiftOffer.Status.COMPLETED:
            continue
        overlap = any(role_covers(offer.role, slot) and role_covers(role, slot)
                      for slot in SLOTS)
        if not overlap:
            continue
        if offer.family_id == family.id:
            if role_covers(offer.role, "cook") and role_covers(offer.role, "delivery"):
                _sync_delivery_run(shift)
                _sync_party(shift)
                _sync_shift_status(shift)
                return offer  # already holds both slots
            # Merge: widen this offer to cover both slots.
            offer.role = ShiftOffer.Role.COOK_DELIVERY
            offer.accepted_role = ShiftOffer.Role.COOK_DELIVERY
            offer.save(update_fields=["role", "accepted_role", "updated_at"])
            _sync_delivery_run(shift)
            _sync_party(shift)
            _sync_shift_status(shift)
            return offer
        displaced.append(offer)
    for offer in displaced:
        # Partial overlap: a cook_delivery family losing only the cook
        # slot keeps delivery (and vice versa) instead of full cancel.
        remaining = [slot for slot in SLOTS
                     if role_covers(offer.role, slot)
                     and not role_covers(role, slot)]
        if remaining:
            offer.role = remaining[0]
            offer.save(update_fields=["role", "updated_at"])
        else:
            offer.status = ShiftOffer.Status.CANCELLED
            offer.responded_at = timezone.now()
            offer.save(update_fields=["status", "responded_at", "updated_at"])
        if notify:
            _notify_family(
                offer.family, "",
                f"Update: your family is no longer assigned to cook/deliver "
                f"for {shift.shelter.name} on {shift.date:%b %d}. "
                f"Thank you for being willing to serve.",
                reference_id=offer.id, program=shift.shelter.program,
                template_kind="signup_update", shift=shift)
    offer = ShiftOffer.objects.filter(
        shift=shift, family=family, role=role,
        status__in=[ShiftOffer.Status.OFFERED,
                    ShiftOffer.Status.ACCEPTED]).first()
    if offer is None:
        # A contributor stepping up to host/delivery widens their
        # existing team row instead of holding two roles.
        offer = ShiftOffer.objects.filter(
            shift=shift, family=family,
            role=ShiftOffer.Role.CONTRIBUTOR,
            status=ShiftOffer.Status.ACCEPTED).first()
    if offer is None:
        # Pending invite with a different invited role: accept
        # into the chosen role on the same invite record.
        offer = ShiftOffer.objects.filter(
            shift=shift, family=family,
            status=ShiftOffer.Status.OFFERED).first()
    offer = offer or ShiftOffer(shift=shift, family=family, role=role)
    offer.role = role
    offer.status = ShiftOffer.Status.ACCEPTED
    offer.accepted_role = role
    if source:
        offer.source = source
    if actor is not None and offer.invited_by_id is None:
        offer.invited_by = actor
    offer.responded_at = timezone.now()
    offer.replacement_requested_at = None
    offer.save()
    _sync_delivery_run(shift)
    _sync_party(shift)
    _sync_shift_status(shift)
    if notify:
        _notify_family(
            family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
            f"Thank you! Your family is confirmed ({role.replace('_', ' + ')}) "
            f"for {shift.shelter.name} on {shift.date:%b %d}.",
            reference_id=offer.id, program=shift.shelter.program,
            template_kind="confirmed", shift=shift)
    return offer



def _family_slots(primary, family):
    slots = set()
    for offer in accepted_offers(primary):
        if offer.family_id != family.id:
            continue
        if offer.role == ShiftOffer.Role.CONTRIBUTOR:
            slots.add("contributor")
        for slot in SLOTS:
            if role_covers(offer.role, slot):
                slots.add(slot)
    return slots


def _emit_assignment_feed(primary, family, slots_before, actor=None):
    """One joined card per newly covered slot (grouped mirrors in
    _assign_family never emit). Retries cover no new slot: silent."""
    from . import feed

    slots_after = _family_slots(primary, family)
    new = slots_after - slots_before
    if "cook" in new:
        role = (ShiftOffer.Role.COOK_DELIVERY
                if "delivery" in slots_after
                else ShiftOffer.Role.COOK)
        feed.emit_joined(primary, family, role, actor=actor)
    elif "delivery" in new:
        feed.emit_joined(primary, family, ShiftOffer.Role.DELIVERY,
                         actor=actor)
    elif "contributor" in new and not slots_before:
        feed.emit_joined(primary, family,
                         ShiftOffer.Role.CONTRIBUTOR, actor=actor)
    if "cook" in slots_after:
        feed.maybe_emit_contributions_opened(primary, actor=actor)


@transaction.atomic

def _close_satisfied_replacements(shift, family, role, actor=None):
    """Organizer assign-directly closes a live substitute request
    for the slot just filled (Kamal, Jan 1 2027)."""
    primary = primary_of(shift)
    for req in ReplacementRequest.objects.filter(
            shift__in=grouped_shifts(primary),
            status__in=[ReplacementRequest.Status.OPEN,
                        ReplacementRequest.Status.CLAIMED]).exclude(
            requested_by_family=family):
        if role_covers(role, req.role) or role_covers(req.role, role):
            if req.claimed_by_family_id is None:
                req.claimed_by_family = family
            req.status = ReplacementRequest.Status.CONFIRMED
            req.confirmed_by = actor
            req.confirmed_at = timezone.now()
            req.save(update_fields=[
                "claimed_by_family", "status", "confirmed_by",
                "confirmed_at", "updated_at"])
            ShiftOffer.objects.filter(
                shift__in=grouped_shifts(primary),
                family=req.requested_by_family, role=req.role,
            ).update(replacement_requested_at=None,
                     updated_at=timezone.now())

def assign_family(shift, family, role, actor=None, notify=True,
                  group_nearby=True, source=None):
    """Assign a role, then link nearby unassigned shelters when
    this is the first team member to join (any role). One funnel
    for organizer assign, application approval, offer accept and
    replacement confirmation; group_nearby=False opts out.

    Grouped rules: reassigning the cook of one shelter to a new
    family detaches that shelter (a detached primary promotes its
    first linked shift, which keeps host/party/delivery). Assigning
    delivery alone on a grouped Signup applies to the whole group
    (one delivery run on the primary). Assigning the same host via
    a linked shift acts on the primary."""
    current = Shift.objects.select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    from apps.programs.access import ensure_family_not_blocked

    ensure_family_not_blocked(current.shelter.program, family)
    primary_before = primary_of(current)
    first_team_join = not accepted_offers(primary_before)
    slots_before = _family_slots(primary_before, family)
    if role == ShiftOffer.Role.CONTRIBUTOR and current.is_linked:
        current = primary_of(current)
    if role == ShiftOffer.Role.DELIVERY and is_grouped(current):
        primary = primary_of(current)
        offer = None
        for grouped in grouped_shifts(primary):
            offer = _assign_family(grouped, family, role, actor=actor,
                                   notify=notify and grouped.pk == primary.pk,
                                   source=source)
        _close_satisfied_replacements(primary, family, role, actor)
        _sync_delivery_run(primary)
        _refresh_group(primary)
        _emit_assignment_feed(primary, family, slots_before,
                              actor=actor)
        return offer
    if role_covers(role, "cook") and is_grouped(current):
        cook = slot_family(current, "cook")
        if cook is not None and cook.id != family.id:
            detach_shift(current)
            current.refresh_from_db()
        elif current.is_linked:
            current = primary_of(current)
    offer = _assign_family(current, family, role, actor=actor,
                           notify=notify, source=source)
    _close_satisfied_replacements(current, family, role, actor)
    if group_nearby and (first_team_join
                         or role == ShiftOffer.Role.COOK_DELIVERY):
        group_nearby_shifts(current, family, actor=actor, notify=notify)
    _emit_assignment_feed(primary_of(current), family, slots_before,
                          actor=actor)
    return offer


@transaction.atomic
def confirm_self_signup(shift, family, role, actor=None, message="",
                        source=ShiftOffer.Source.MANUAL):
    """Instant confirmation for an open slot (issue #87, Kamal
    Dec 25 2026): first family in gets it, no pending ask.

    Race-safe: the shift row is locked and the slot re-checked
    inside the transaction, so a slot filled meanwhile raises
    ValueError instead of displacing the family that got it.
    Blocked numbers are refused here too (assign_family re-checks
    via ensure_family_not_blocked), so a blocked family can never
    be instant-confirmed. Confirmation WhatsApp + inbox mirror
    come from assign_family; organizers get an inbox alert.
    Returns the approved ShiftApplication record."""
    from apps.programs.access import ensure_family_not_blocked

    locked = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    ensure_family_not_blocked(locked.shelter.program, family)
    if locked.date < timezone.localdate():
        raise ValueError("That signup has passed, so you can no "
                         "longer sign up for it.")
    if locked.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED):
        raise ValueError("This shift is no longer open.")
    if not slot_open(locked, role):
        raise ValueError(role_closed_reason(locked, role)
                         or "That slot is already filled. Watch the "
                         "replacement list for openings.")
    assign_family(locked, family, role, actor=actor, source=source)
    application, _created = ShiftApplication.objects.update_or_create(
        shift=locked, family=family, role=role,
        status=ShiftApplication.Status.PENDING,
        defaults={"message": message or ""})
    application.status = ShiftApplication.Status.APPROVED
    application.reviewed_at = timezone.now()
    application.save(update_fields=["status", "reviewed_at", "updated_at"])
    # Other legacy pending asks for a now-filled slot close
    # out, told why (no new pending ask can be created).
    for other in locked.applications.filter(
            status=ShiftApplication.Status.PENDING).exclude(
            pk=application.pk):
        if not slot_open(locked, other.role):
            other.status = ShiftApplication.Status.REJECTED
            other.rejection_reason = "Slot filled by another family."
            other.reviewed_at = timezone.now()
            other.save(update_fields=[
                "status", "rejection_reason", "reviewed_at", "updated_at"])
            notify_family(
                other.family,
                f"Thank you for asking to serve at "
                f"{locked.shelter.name} on {locked.date:%b %d}; "
                "that slot is now filled. Please see other "
                "Signups in the app.",
                program=locked.shelter.program, reference_id=other.id,
                shift=locked)
    _alert_organizers_signup(locked, family, role, actor=actor)
    notify_team_families(
        locked,
        f"{family.name} joined your Signup team "
        f"({role.replace('_', ' + ')}) for {locked.shelter.name} "
        f"on {locked.date:%b %d}.",
        actor=actor, exclude_family_ids=[family.id],
        reference_type="shift",
        dedupe_prefix=f"team_joined:{locked.id}:{family.id}")
    return application


def _alert_organizers_signup(shift, family, role, actor=None):
    """Organizer alert when a family instant-confirms: inbox+push,
    WhatsApp when organizer_alert is configured. Actor excluded."""
    try:
        notify_organizers(
            shift.shelter.program,
            f"{family.name} signed up ({role.replace('_', ' + ')}) "
            f"for {shift.shelter.name} on {shift.date:%b %d}. "
            "Confirmed automatically; unassign in the app if this "
            "needs to change.",
            actor=actor, shelters=[shift.shelter],
            reference_type="shift", reference_id=shift.id,
            dedupe_prefix=f"signup_confirmed:{shift.id}:{family.id}")
    except Exception:  # alert must never break the signup
        logger.exception("organizer signup alert failed")


def _slot_reopened(shift, role):
    if role == ShiftOffer.Role.CONTRIBUTOR:
        return slot_open(shift, role)
    return any(slot_family(shift, slot) is None
               for slot in SLOTS if role_covers(role, slot))


@transaction.atomic
def unassign_slot(shift, role, actor=None, notify=True, _in_group=False,
                  family_id=None):
    """Remove whoever holds the given slot(s). Returns affected offers.

    Cook (or cook+delivery) unassign detaches that one shelter from
    its group first: the rest keep their host, party and delivery
    (detaching the primary promotes a linked shift). Delivery-only
    unassign on a grouped Signup removes the delivery family from
    the whole group and clears the primary delivery run. The
    combined cook_delivery role clears BOTH slots on the detached
    shelter even when two different families split them (each is
    cancelled and notified); the remaining group keeps its own
    cook and delivery families untouched."""
    if role not in ShiftOffer.Role.values:
        raise ValueError(f"role must be one of {ShiftOffer.Role.values}")
    shift = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    if role == ShiftOffer.Role.DELIVERY and is_grouped(shift) \
            and not _in_group:
        primary = primary_of(shift)
        affected = []
        for grouped in grouped_shifts(primary):
            affected += unassign_slot(
                grouped, role, actor=actor, _in_group=True,
                notify=notify and grouped.pk == primary.pk)
        if affected and _slot_reopened(primary, role):
            from . import feed

            feed.emit_slot_reopened(primary, role, actor=actor)
        return affected
    if role_covers(role, "cook") and is_grouped(shift):
        detach_shift(shift)
        shift.refresh_from_db()
    affected = []
    for offer in accepted_offers(shift):
        if offer.status == ShiftOffer.Status.COMPLETED:
            continue
        if family_id and str(offer.family_id) != str(family_id):
            continue
        if role == ShiftOffer.Role.CONTRIBUTOR:
            if offer.role != ShiftOffer.Role.CONTRIBUTOR:
                continue
        elif not any(role_covers(offer.role, slot)
                     and role_covers(role, slot) for slot in SLOTS):
            continue
        remaining = [slot for slot in SLOTS
                     if role_covers(offer.role, slot)
                     and not role_covers(role, slot)]
        if remaining:
            offer.role = remaining[0]
            offer.save(update_fields=["role", "updated_at"])
        else:
            offer.status = ShiftOffer.Status.CANCELLED
            offer.responded_at = timezone.now()
            offer.save(update_fields=["status", "responded_at", "updated_at"])
        affected.append(offer)
        if notify:
            _notify_family(
                offer.family, "",
                f"Update: your family is no longer assigned for "
                f"{shift.shelter.name} on {shift.date:%b %d}.",
                reference_id=offer.id, program=shift.shelter.program,
                template_kind="signup_update", shift=shift)
    _sync_delivery_run(shift)
    _sync_party(shift)
    _sync_shift_status(shift)
    if affected and not _in_group and _slot_reopened(shift, role):
        from . import feed

        feed.emit_slot_reopened(shift, role, actor=actor)
    return affected


@transaction.atomic
def confirm_replacement(req, actor=None):
    """Move the assignment to the claiming family (original released)."""
    # of=("self",): claimed_by_family is nullable, so select_related makes
    # an outer join and Postgres rejects FOR UPDATE on its nullable side.
    req = ReplacementRequest.objects.select_for_update(
        of=("self",)).select_related(
        "shift", "shift__shelter", "claimed_by_family",
        "requested_by_family").get(pk=req.pk)
    if req.status != ReplacementRequest.Status.CLAIMED \
            or req.claimed_by_family_id is None:
        raise ValueError("Only a claimed replacement can be confirmed.")
    if req.role == ShiftOffer.Role.CONTRIBUTOR \
            and req.claimed_by_family_id != req.requested_by_family_id:
        # Issue #140: _assign_family only releases families whose
        # role overlaps a single-family slot (host/delivery), so a
        # contributor swap must release the original explicitly.
        # Release before assigning so a swap at the contributor
        # cap is not refused; check blocked first so a refused
        # assign cannot strand the team without the original.
        # The whole confirm is one transaction, so a later failure
        # rolls the release back too.
        from apps.programs.access import ensure_family_not_blocked

        ensure_family_not_blocked(
            req.shift.shelter.program, req.claimed_by_family)
        primary = primary_of(req.shift)
        Shift.objects.select_for_update().get(pk=primary.pk)
        ShiftOffer.objects.filter(
            shift__in=grouped_shifts(primary),
            family=req.requested_by_family,
            role=ShiftOffer.Role.CONTRIBUTOR,
            status=ShiftOffer.Status.ACCEPTED,
        ).update(status=ShiftOffer.Status.CANCELLED,
                 responded_at=timezone.now(),
                 replacement_requested_at=None,
                 updated_at=timezone.now())
    assign_family(req.shift, req.claimed_by_family, req.role, actor=actor)
    req.status = ReplacementRequest.Status.CONFIRMED
    req.confirmed_by = actor
    req.confirmed_at = timezone.now()
    req.save(update_fields=["status", "confirmed_by", "confirmed_at",
                            "updated_at"])
    notify_family(req.requested_by_family,
                  f"A replacement family is confirmed for "
                  f"{req.shift.shelter.name} on {req.shift.date:%b %d}. "
                  f"Thank you for letting us know early.",
                  program=req.shift.shelter.program, reference_id=req.id,
                  shift=req.shift)
    return req




def cleanup_legacy_asks(apply=False, today=None):
    """One-time legacy pending-ask cleanup (Kamal, Dec 28 2026).

    Dry-run by default: simulates the whole pass (including slot
    fills caused by earlier confirmations) and changes/sends
    nothing. With apply=True:

    - ShiftApplications, earliest first: a future Signup with the
      role still open confirms that family instantly (contributors
      unlimited; cook/delivery slots singly). Later asks
      for a slot filled by this cleanup close with a "slot is now
      filled, see other Signups" notice. Past/cancelled Signups,
      slots already filled before the cleanup, blocked families,
      and families already on the team close quietly.
    - JoinRequests: pending cook-together asks close quietly
      (cook-together folded into instant contributor join;
      accepted legacy guests were converted by migration 0022).

    Idempotent: no pending rows left means a second run is all
    zeroes and sends nothing. Counts only; no names in the report.
    """
    from apps.programs.access import family_blocked

    today = today or timezone.localdate()
    counts = {
        "dry_run": not apply,
        "applications_pending": 0,
        "applications_confirmed": 0,
        "applications_closed_notified": 0,
        "applications_closed_quietly": 0,
        "join_requests_pending": 0,
        "join_requests_accepted": 0,
        "join_requests_closed": 0,
    }
    applications = list(
        ShiftApplication.objects.filter(
            status=ShiftApplication.Status.PENDING)
        .select_related("shift__shelter__program", "family")
        .order_by("created_at", "id"))
    counts["applications_pending"] = len(applications)
    processed = set()
    shift_state = {}

    def state_for(shift):
        primary = primary_of(shift)
        state = shift_state.get(primary.id)
        if state is None:
            cook = slot_family(primary, "cook")
            delivery = slot_family(primary, "delivery")
            contributors = {f.id for f in contributor_families(primary)}
            state = {
                "primary": primary,
                "cook": cook.id if cook else None,
                "delivery": delivery.id if delivery else None,
                "contributors": set(contributors),
                "team": {f.id for f in team_families(primary)},
                "initial_cook": cook.id if cook else None,
                "initial_delivery": delivery.id if delivery else None,
                "initial_contributors": len(contributors),
            }
            shift_state[primary.id] = state
        return state

    def role_open(state, role, initial=False):
        if role == ShiftOffer.Role.CONTRIBUTOR:
            return True  # unlimited contributors (Dec 28 2026)
        return all(
            state[("initial_" if initial else "") + slot] is None
            for slot in SLOTS if role_covers(role, slot))

    def close_application(app, notified, reason):
        processed.add(app.id)
        key = ("applications_closed_notified" if notified
               else "applications_closed_quietly")
        counts[key] += 1
        if not apply:
            return
        app.status = ShiftApplication.Status.REJECTED
        app.rejection_reason = reason
        app.reviewed_at = timezone.now()
        app.save(update_fields=["status", "rejection_reason",
                                "reviewed_at", "updated_at"])
        if notified:
            try:
                notify_family(
                    app.family,
                    f"Thank you for asking to serve at "
                    f"{app.shift.shelter.name} on "
                    f"{app.shift.date:%b %d}; that slot is now "
                    "filled. Please see other Signups in the app.",
                    program=app.shift.shelter.program,
                    reference_id=app.id, shift=app.shift,
                    reference_type="shift_application",
                    dedupe_key=f"legacy_ask_slot_filled:{app.id}")
            except Exception:
                logger.exception("legacy ask closure notice failed")

    for app in applications:
        if app.id in processed:
            continue
        shift, primary = app.shift, primary_of(app.shift)
        state = state_for(shift)
        if shift.date < today or primary.date < today or \
                shift.status in (Shift.Status.COMPLETED,
                                 Shift.Status.CANCELLED) or \
                primary.status in (Shift.Status.COMPLETED,
                                   Shift.Status.CANCELLED):
            close_application(
                app, notified=False,
                reason="Legacy ask closed: Signup passed or cancelled.")
            continue
        if app.family_id in state["team"]:
            close_application(
                app, notified=False,
                reason="Legacy ask closed: family already on the team.")
            continue
        if family_blocked(shift.shelter.program, app.family):
            close_application(
                app, notified=False,
                reason="Legacy ask closed: family cannot sign up.")
            continue
        if not role_open(state, app.role):
            # Filled before this cleanup closes quietly; filled by
            # an earlier confirmation in this pass is told why.
            close_application(
                app, notified=role_open(state, app.role, initial=True),
                reason="Slot filled by another family.")
            continue
        # Same family's other asks for this Signup are duplicates
        # once this one confirms; close them quietly first so the
        # confirmation does not tell the family its own slot filled.
        for other in applications:
            if other.id == app.id or other.id in processed:
                continue
            if other.family_id == app.family_id and \
                    primary_of(other.shift).id == primary.id:
                close_application(
                    other, notified=False,
                    reason="Legacy ask closed: family confirmed.")
        if apply:
            pending_before = set(shift.applications.filter(
                status=ShiftApplication.Status.PENDING)
                .values_list("id", flat=True))
            try:
                confirm_self_signup(shift, app.family, app.role,
                                    message=app.message)
            except ValueError:
                close_application(
                    app, notified=False,
                    reason="Legacy ask closed: slot no longer open.")
                continue
            # confirm_self_signup already closed + notified other
            # pending asks on this exact Signup whose role filled.
            for other in applications:
                if other.id in pending_before and \
                        other.id not in processed and other.id != app.id:
                    other.refresh_from_db(fields=["status"])
                    if other.status != ShiftApplication.Status.PENDING:
                        processed.add(other.id)
                        counts["applications_closed_notified"] += 1
        processed.add(app.id)
        counts["applications_confirmed"] += 1
        state["team"].add(app.family_id)
        if app.role == ShiftOffer.Role.CONTRIBUTOR:
            state["contributors"].add(app.family_id)
        for slot in SLOTS:
            if role_covers(app.role, slot):
                state[slot] = app.family_id
        if not apply:
            # Simulate confirm_self_signup closing other pending
            # asks on this exact Signup whose role just filled.
            for other in applications:
                if other.id in processed or other.shift_id != shift.id:
                    continue
                if not role_open(state, other.role):
                    close_application(
                        other, notified=True,
                        reason="Slot filled by another family.")

    joins = list(
        JoinRequest.objects.filter(status=JoinRequest.Status.PENDING)
        .order_by("created_at", "id"))
    counts["join_requests_pending"] = len(joins)
    counts["join_requests_closed"] = len(joins)
    if apply:
        for join in joins:
            join.status = JoinRequest.Status.CANCELLED
            join.responded_at = timezone.now()
            join.save(update_fields=["status", "responded_at",
                                     "updated_at"])
    return counts

# --- Signup lifecycle: Pics/details needed -> Ready -> Completed ---

def _join_names(names):
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def sunday_post_caption(shift, family_name=""):
    """Auto copy-paste FB/IG caption from host-submitted details.
    Thanks the host family, contributor families, and the delivery
    family (each once; a cook+delivery host is thanked once).
    Grouped: one post on the primary, every shelter + its meals.
    An organizer-edited caption overrides this everywhere; see
    thank_you_caption_state."""
    shift = primary_of(shift)
    grouped = grouped_shifts(shift)
    cook = slot_family(shift, "cook")
    from apps.core.utils import display_name
    typed = str(family_name or "").strip()
    from apps.core.utils import is_placeholder_family_name as _is_ph
    family = (display_name(typed) if typed and not _is_ph(typed)
              else display_name(cook.name) if cook else "Our volunteers")
    meals = shift.host_meals_count or sum(
        g.meals_needed for g in grouped)
    places = " and ".join(
        f"{g.shelter.name} ({g.meals_needed} meals)"
        if len(grouped) > 1 else g.shelter.name for g in grouped)
    lines = [
        f"Thank you, {family}!",
        "",
        f"On Sunday, {shift.date:%B %d}, they prepared "
        + (f"{shift.host_meal} " if shift.host_meal else "meals ")
        + f"for {meals} people at {places}.",
    ]
    # Contributors + delivery get their own thanks. Placeholder
    # family names never reach the public caption.
    thanked_ids = {cook.id} if cook else set()
    contributor_names = []
    for fam in contributor_families(shift):
        if fam.id in thanked_ids or _is_ph(fam.name):
            continue
        thanked_ids.add(fam.id)
        contributor_names.append(display_name(fam.name))
    if contributor_names:
        lines += ["", f"Thank you to {_join_names(contributor_names)} "
                      "for contributing to the meal."]
    delivery = slot_family(shift, "delivery")
    if (delivery is not None and delivery.id not in thanked_ids
            and not _is_ph(delivery.name)):
        lines += ["", f"Thank you to {display_name(delivery.name)} "
                      "for delivering the meals."]
    menu = ", ".join(m.name for m in shift.menu_items.all())
    if menu and not shift.host_meal:
        lines += ["", f"Menu: {menu}"]
    # Attendee text is Ring 2 and may name children: never
    # auto-publish it in a thank-you caption. The organizer can
    # add names deliberately in the editor.
    lines += ["", "Together We Serve Better.",
              "#Annalakshmi #SewaSeattle #FoodService"]
    return "\n".join(lines)


class ThankYouPostConflict(ValueError):
    """Editor save refused because of the Signup's stage (409):
    completed/cancelled posts are read-only, and a post cannot be
    edited before the Signup reaches waiting-for-pics."""


def thank_you_caption_state(shift, family_name=""):
    """Effective caption + editor metadata for one Signup.

    caption: the organizer-edited text when present, else the
    frozen final text after posting, else the auto caption.
    auto_caption: always freshly generated (family_name previews a
    placeholder-name fix in the auto text only; it never clobbers
    an edited caption). details_changed: host details moved since
    the edit, so the organizer can choose reset-to-auto instead of
    the edit silently going stale. Never true after completion:
    the final text is the record of what was posted."""
    primary = primary_of(shift)
    auto = sunday_post_caption(primary, family_name=family_name)
    stored = (primary.thank_you_caption or "").strip()
    edited = bool(stored and primary.thank_you_caption_edited_at)
    editor = primary.thank_you_caption_edited_by
    return {
        "caption": stored or auto,
        "auto_caption": auto,
        "caption_is_edited": edited,
        "caption_edited_by": (
            {"id": str(editor.id),
             "name": (editor.name or "").strip() or "Organizer"}
            if edited and editor is not None else None),
        "caption_edited_at": (
            primary.thank_you_caption_edited_at.isoformat()
            if edited else None),
        "details_changed": bool(
            edited
            and primary.lifecycle_stage != Shift.Stage.COMPLETED
            and (primary.thank_you_caption_auto_snapshot or "") != auto),
    }


def post_photo_payloads(shift, user=None):
    """Photo objects for the thank-you editor/queue, selected pics
    first in post order (sort_order 0 = cover), then the rest in
    upload order. A pic is effectively selected only when it is
    marked selected AND consent is confirmed right now; a
    non-consented pic always reads selected=False, sort_order=None.
    can_delete mirrors DELETE photos/{id}/ (uploader, host family,
    or organizer of the program)."""
    from apps.core.permissions import get_user_family, is_coordinator
    from apps.core.utils import photo_public_url

    primary = primary_of(shift)
    photos = [ph for ph in primary.photos.all()
              if ph.image or ph.image_url]
    selected = sorted(
        (ph for ph in photos
         if ph.selected_for_post and ph.consent_confirmed),
        key=lambda ph: (ph.post_sort_order is None,
                        ph.post_sort_order or 0,
                        ph.created_at, str(ph.id)))
    order = {ph.id: idx for idx, ph in enumerate(selected)}
    rest = sorted((ph for ph in photos if ph.id not in order),
                  key=lambda ph: (ph.created_at, str(ph.id)))
    can_delete_all = False
    host_family_id = None
    if user is not None and getattr(user, "is_authenticated", False):
        can_delete_all = is_coordinator(
            user, program=primary.shelter.program)
        fam = get_user_family(user)
        cook = slot_family(primary, "cook")
        if fam is not None and cook is not None and fam.id == cook.id:
            host_family_id = fam.id
    payloads = []
    for ph in selected + rest:
        payloads.append({
            "id": str(ph.id),
            "url": photo_public_url(ph),
            "consent_confirmed": bool(ph.consent_confirmed),
            "can_delete": bool(
                can_delete_all or host_family_id is not None
                or (user is not None
                    and getattr(user, "is_authenticated", False)
                    and ph.uploaded_by_id == user.id)),
            "selected": ph.id in order,
            "sort_order": order.get(ph.id),
            "flagged_for_removal": bool(
                getattr(ph, "flagged_for_removal_at", None)),
            "flagged_for_removal_reason":
                getattr(ph, "flagged_for_removal_reason", "") or "",
            "caption": ph.caption or "",
            "created_at": ph.created_at.isoformat(),
        })
    return payloads


def selected_photo_urls(payloads):
    """Legacy URL list: only the postable pics (selected +
    consented), in post order. Never a non-consented URL."""
    return [p["url"] for p in payloads if p["selected"] and p["url"]]


from apps.core.utils import (  # noqa: E402
    is_placeholder_family_name,
)


def _apply_family_name(shift, family_name):
    """Organizer/host can fix a placeholder family name inline at
    host-submit/post time; otherwise Ready items are stuck forever."""
    shift = primary_of(shift)
    name = str(family_name or "").strip()
    if is_placeholder_family_name(name):
        return
    cook = slot_family(shift, "cook")
    if cook is not None and is_placeholder_family_name(cook.name):
        cook.name = name
        cook.save(update_fields=["name", "updated_at"])


def _placeholder_family(shift):
    cook = slot_family(primary_of(shift), "cook")
    return cook is None or is_placeholder_family_name(cook.name)


@transaction.atomic
def update_thank_you_post(shift, actor, caption=_UNSET,
                          reset_caption=False,
                          selected_photo_ids=_UNSET, family_name=""):
    """Organizer editor save (PATCH shifts/<id>/post/): edited
    caption and/or selected pics in post order, on the primary.

    - caption: stored as the edited caption (edited_by/at stamped,
      auto snapshot taken for details_changed). reset_caption (or
      caption=None at the view) clears the edit back to auto.
    - selected_photo_ids: the full selected set in post order
      (first = cover; empty list = post with no pics). Every pic
      must belong to the primary Signup and have consent confirmed
      right now; anything else is refused whole, nothing saved.
      Deselected pics stay on the Signup/Feed/history.
    - family_name: placeholder-name fix, same as host-submit/post.
      It regenerates the auto caption only; an edited caption is
      never clobbered (details_changed flags the difference).
    Completed/cancelled (and not-yet-waiting) Signups raise
    ThankYouPostConflict; the view maps that to 409. Organizer
    permission is the view's gate, same as GET post."""
    import uuid as _uuid

    primary = primary_of(shift)
    primary = (Shift.objects.select_for_update()
               .select_related("shelter__program")
               .get(pk=primary.pk))
    stage = primary.lifecycle_stage
    if stage == Shift.Stage.COMPLETED:
        raise ThankYouPostConflict(
            "This thank-you post is already completed and cannot "
            "be edited.")
    if stage not in (Shift.Stage.WAITING_FOR_PICS,
                     Shift.Stage.READY_FOR_POST):
        raise ThankYouPostConflict(
            "This Signup is not waiting for pics or ready for post, "
            "so its thank-you post cannot be edited yet.")
    if reset_caption and caption is not _UNSET:
        raise ValueError(
            "Send either caption or reset_caption, not both.")
    # Placeholder fix first, so the auto snapshot/reset below use
    # the real family name. Rollback on any later refusal.
    _apply_family_name(primary, family_name)
    update_fields = []
    if reset_caption:
        primary.thank_you_caption = ""
        primary.thank_you_caption_edited_by = None
        primary.thank_you_caption_edited_at = None
        primary.thank_you_caption_auto_snapshot = ""
        update_fields += ["thank_you_caption",
                          "thank_you_caption_edited_by",
                          "thank_you_caption_edited_at",
                          "thank_you_caption_auto_snapshot"]
    elif caption is not _UNSET:
        if not isinstance(caption, str) or not caption.strip():
            raise ValueError(
                "Caption cannot be empty. Use reset_caption to go "
                "back to the auto caption.")
        if len(caption.strip()) > 5000:
            raise ValueError("Caption is too long (5000 characters max).")
        primary.thank_you_caption = caption.strip()
        primary.thank_you_caption_edited_by = actor
        primary.thank_you_caption_edited_at = timezone.now()
        primary.thank_you_caption_auto_snapshot = sunday_post_caption(
            primary)
        update_fields += ["thank_you_caption",
                          "thank_you_caption_edited_by",
                          "thank_you_caption_edited_at",
                          "thank_you_caption_auto_snapshot"]
    if selected_photo_ids is not _UNSET:
        if not isinstance(selected_photo_ids, (list, tuple)):
            raise ValueError(
                "selected_photo_ids must be a list of photo ids "
                "in post order.")
        wanted = []
        for raw in selected_photo_ids:
            try:
                wanted.append(_uuid.UUID(str(raw)))
            except (TypeError, ValueError, AttributeError):
                raise ValueError(
                    "selected_photo_ids must be photo ids.") from None
        if len(set(wanted)) != len(wanted):
            raise ValueError(
                "selected_photo_ids contains a duplicate photo.")
        photos = list(Photo.objects.select_for_update()
                      .filter(shift=primary))
        by_id = {ph.id: ph for ph in photos}
        for photo_id in wanted:
            photo = by_id.get(photo_id)
            if photo is None:
                raise ValueError(
                    "Every selected pic must belong to this Signup.")
            if not photo.consent_confirmed:
                raise ValueError(
                    "Only pics with confirmed consent can be "
                    "selected for the thank-you post.")
            if not photo.image and not photo.image_url:
                raise ValueError(
                    "A selected pic must have an image.")
        wanted_order = {pid: idx for idx, pid in enumerate(wanted)}
        for photo in photos:
            if photo.id in wanted_order:
                photo.selected_for_post = True
                photo.post_sort_order = wanted_order[photo.id]
            else:
                photo.selected_for_post = False
                photo.post_sort_order = None
        if photos:
            Photo.objects.bulk_update(
                photos, ["selected_for_post", "post_sort_order"])
    if update_fields:
        primary.save(update_fields=update_fields + ["updated_at"])
    # Fresh photos relation for the payload the view renders.
    if hasattr(primary, "_prefetched_objects_cache"):
        primary._prefetched_objects_cache.pop("photos", None)
    return primary


def host_submit_prefill(shift):
    """Prefill for the host-submit form (attendees / meal / meals).

    Already-submitted values win. Otherwise:
    - attendees: host family + contributor families (family
      names only — this text lands in the public thank-you
      caption, so no member/minor names are prefilled).
    - meal: the Signup menu.
    - meals_count: delivery run's meals_delivered when recorded,
      else the Signup's meals_needed target.
    `sources` says where each value came from so the client can
    label prefilled fields ("from your menu") and never present a
    guess as confirmed fact. Nothing here is saved.
    """
    from apps.core.utils import display_name

    shift = primary_of(shift)
    grouped = grouped_shifts(shift)
    cook = slot_family(shift, "cook")

    attendee_names, attendees_source = [], "none"
    if (shift.host_attendees or "").strip():
        attendees, attendees_source = shift.host_attendees, "submitted"
        attendee_names = [n.strip() for n in attendees.split(",")
                          if n.strip()]
    else:
        if cook is not None and not is_placeholder_family_name(cook.name):
            attendee_names.append(display_name(cook.name))
        for fam in contributor_families(shift):
            name = display_name(fam.name)
            if name and name not in attendee_names:
                attendee_names.append(name)
        attendees = ", ".join(attendee_names)
        attendees_source = "contributors" if len(attendee_names) > 1 else (
            "host_family" if attendee_names else "none")

    menu_names = [m.name for m in shift.menu_items.all()]
    meal_source = "menu" if menu_names else "none"
    if (shift.host_meal or "").strip():
        meal, meal_source = shift.host_meal, "submitted"
    else:
        meal = ", ".join(menu_names)

    run = DeliveryRun.objects.filter(shift=shift).first()
    if shift.host_meals_count:
        meals_count, meals_source = shift.host_meals_count, "submitted"
    elif run is not None and run.meals_delivered:
        meals_count, meals_source = run.meals_delivered, "delivery_run"
    elif grouped:
        # Grouped target is the combined total; per-shelter meals
        # stay on the linked shifts.
        meals_count = sum(g.meals_needed for g in grouped)
        meals_source = "meals_needed"
    else:
        meals_count, meals_source = None, "none"

    checklist = waiting_for_pics_checklist(shift)
    from apps.core.utils import public_media_url
    role_by_family = {}
    for offer in accepted_offers(shift):
        role_by_family.setdefault(offer.family_id, offer.role)
    team_detail = []
    for fam in team_families(shift):
        role = role_by_family.get(fam.id, "contributor")
        team_detail.append({
            "family_id": str(fam.id),
            "family_name": display_name(fam.name),
            "role": ("host" if role in ("cook", "cook_delivery")
                     else role),
            "members": [
                {"id": str(m.id), "name": m.name,
                 "is_minor": bool(m.is_minor)}
                for m in fam.members.all()],
        })
    photo_rows = [{
        "id": str(ph.id),
        "url": (public_media_url(ph.image.url)
                if ph.image else ph.image_url),
        "consent_confirmed": bool(ph.consent_confirmed),
        "caption": ph.caption or "",
    } for ph in shift.photos.all()]
    return {
        "shift_id": str(shift.id),
        "stage": shift.lifecycle_stage,
        "lifecycle_stage": shift.lifecycle_stage,
        "lifecycle_label": shift.lifecycle_label,
        "can_submit": shift.lifecycle_stage == Shift.Stage.WAITING_FOR_PICS,
        # Flat fields named exactly like the POST body.
        "attendees": attendees,
        "attendee_names": attendee_names,
        "meal": meal,
        "meals_count": meals_count,
        "family_name": (display_name(cook.name)
                        if cook is not None
                        and not is_placeholder_family_name(cook.name)
                        else ""),
        "needs_family_name": _placeholder_family(shift),
        "menu_names": menu_names,
        "primary_shift_id": str(shift.id),
        "linked_shifts": [
            {"shift_id": str(g.id), "shelter_id": str(g.shelter_id),
             "name": g.shelter.name, "meals_needed": g.meals_needed}
            for g in grouped[1:]],
        "total_meals": sum(g.meals_needed for g in grouped),
        "photo_count": shift.photos.count(),
        "consented_photo_count": shift.consented_photo_count,
        "checklist": checklist["items"],
        "missing": checklist["missing"],
        "sources": {"attendees": attendees_source, "meal": meal_source,
                    "meals_count": meals_source},
        "prefill": {"attendees": attendees, "meal": meal,
                    "meals_count": meals_count},
        "team_families": team_detail,
        "photos": photo_rows,
        "completion_source": shift.completion_source,
        "completion_label": shift.completion_label,
    }


@transaction.atomic
def submit_host_details(shift, actor, attendees, meal, meals_count, family_name=""):
    """Host confirms pics/attendees/meal/meals on the PRIMARY ->
    Ready for post, propagated to linked shifts."""
    from apps.core.permissions import is_coordinator

    shift = primary_of(shift)
    _apply_family_name(shift, family_name)
    if _placeholder_family(shift):
        raise ValueError(
            "Add your real family name first (family_name), so "
            "the thank-you post does not say 'My family'.")
    if shift.lifecycle_stage != Shift.Stage.WAITING_FOR_PICS:
        raise ValueError("This Signup does not need pics or details.")
    if not str(attendees or "").strip():
        raise ValueError("Confirm who attended.")
    if not str(meal or "").strip():
        raise ValueError("Confirm the meal prepared.")
    try:
        meals_count = int(meals_count)
    except (TypeError, ValueError):
        raise ValueError("Confirm the number of meals.") from None
    if meals_count <= 0:
        raise ValueError("Number of meals must be more than zero.")
    if not shift.photos.filter(consent_confirmed=True).exists():
        raise ValueError("Upload at least one picture first.")
    shift.host_attendees = str(attendees).strip()
    shift.host_meal = str(meal).strip()
    shift.host_meals_count = meals_count
    shift.host_submitted_at = timezone.now()
    shift.host_submitted_by = actor
    shift.status = Shift.Status.READY_FOR_POST
    if not shift.completion_source:
        cook = slot_family(shift, "cook")
        shift.completion_source = (
            "host" if cook is not None
            and _actor_family_id(actor) == cook.id else "organizer")
        shift.completion_at = timezone.now()
    shift.save(update_fields=[
        "host_attendees", "host_meal", "host_meals_count",
        "host_submitted_at", "host_submitted_by", "status",
        "completion_source", "completion_at", "updated_at"])
    _propagate_status(shift)
    record_unconfirmed_delivery(
        shift, meals_count, organizer_override=is_coordinator(
            actor, program=shift.shelter.program))
    cook = slot_family(shift, "cook")
    notify_organizers(
        shift.shelter.program,
        f"{cook.name if cook else 'The host family'} submitted "
        f"pictures and details for {shift.shelter.name} on "
        f"{shift.date:%b %d}. The Signup is ready for the "
        "thank-you post.",
        actor=actor, shelters=[shift.shelter],
        reference_type="shift", reference_id=shift.id,
        dedupe_prefix=f"host_submit:{shift.id}")
    from . import feed
    from .models import FeedEvent

    feed.emit_thank_you(shift, FeedEvent.Kind.THANK_YOU_READY,
                        actor=actor)
    return shift


@transaction.atomic
def confirm_sunday_posted(shift, actor, family_name=""):
    """Organizer copied caption, made FB/IG post -> Completed on the
    primary, propagated to linked shifts."""
    shift = primary_of(shift)
    _apply_family_name(shift, family_name)
    if _placeholder_family(shift):
        raise ValueError(
            "Add the host family's real name before posting "
            "(family_name), so the thank-you post does not say "
            "'My family'.")
    if shift.lifecycle_stage != Shift.Stage.READY_FOR_POST:
        raise ValueError("This Signup is not ready for post.")
    # Consent recheck at post time: a pic selected earlier whose
    # consent was withdrawn must be deselected before completing,
    # never silently posted.
    if shift.photos.filter(
            selected_for_post=True, consent_confirmed=False).filter(
            Q(image_url__gt="") | (Q(image__isnull=False)
                                   & ~Q(image=""))).exists():
        raise ValueError(
            "A selected pic no longer has confirmed consent. "
            "Deselect it in the thank-you post editor first.")
    # Freeze the final caption (edited text when present, else the
    # auto caption) as the record of what was posted. A typed
    # family_name only regenerates the auto text; it never
    # clobbers an edited caption.
    if not (shift.thank_you_caption or "").strip():
        shift.thank_you_caption = sunday_post_caption(shift)
        shift.thank_you_caption_auto_snapshot = shift.thank_you_caption
    shift.posted_at = timezone.now()
    shift.posted_by = actor
    shift.status = Shift.Status.COMPLETED
    shift.save(update_fields=[
        "thank_you_caption", "thank_you_caption_auto_snapshot",
        "posted_at", "posted_by", "status", "updated_at"])
    _propagate_status(shift)
    # Signups made ready before this step existed.
    record_unconfirmed_delivery(shift, shift.host_meals_count)
    for fam in team_families(shift):
        if _actor_family_id(actor) == fam.id:
            continue
        try:
            _notify_family(
                fam, settings.WHATSAPP_SERVICE_COMPLETED_TEMPLATE,
                f"Thank you! Your Annalakshmi service for "
                f"{shift.shelter.name} on {shift.date:%b %d} is "
                "complete and the thank-you post is shared.",
                reference_id=shift.id,
                program=shift.shelter.program,
                template_kind="service_completed", shift=shift,
                reference_type="shift",
                dedupe_key=f"service_completed:{shift.id}:{fam.id}")
        except Exception:
            logger.exception("service completed notice failed")
    from . import feed
    from .models import FeedEvent

    feed.emit_thank_you(shift, FeedEvent.Kind.THANK_YOU_POSTED,
                        actor=actor)
    return shift


# --- Pics/details chase (O4) ------------------------------------

def waiting_for_pics_checklist(shift):
    """What the organizer still needs from the host family.

    Mirrors submit_host_details' requirements exactly, so the
    checklist never says ready when submit would refuse (or the
    reverse): consented pics, attendees, meal, meals count, and a
    real (non-placeholder) family name.
    """
    shift = primary_of(shift)
    cook = slot_family(shift, "cook")
    pics = shift.photos.filter(consent_confirmed=True).count()
    items = [
        {"key": "pics", "label": "Pictures shared (with consent)",
         "done": pics > 0,
         "detail": f"{pics} picture(s) shared with consent" if pics
         else "No consented pictures yet"},
        {"key": "attendees", "label": "Who attended",
         "done": bool((shift.host_attendees or "").strip()),
         "detail": shift.host_attendees or "Not confirmed yet"},
        {"key": "meal", "label": "Meal prepared",
         "done": bool((shift.host_meal or "").strip()),
         "detail": shift.host_meal or "Not confirmed yet"},
        {"key": "meals", "label": "Number of meals",
         "done": bool(shift.host_meals_count),
         "detail": (f"{shift.host_meals_count} meals"
                    if shift.host_meals_count else "Not confirmed yet")},
        {"key": "family_name", "label": "Real family name",
         "done": not _placeholder_family(shift),
         "detail": (cook.name if cook and not _placeholder_family(shift)
                    else "Still a placeholder name")},
    ]
    missing = [i["key"] for i in items if not i["done"]]
    return {"items": items, "missing": missing, "ready": not missing,
            "photo_count": shift.photos.count(),
            "consented_photo_count": pics}


def last_nudge_at(shift):
    from apps.communications.models import NotificationLog

    log = NotificationLog.objects.filter(
        reference_type="waiting_for_pics_nudge",
        reference_id=str(primary_of(shift).id)).order_by(
        "-created_at").first()
    return log.created_at if log else None


NUDGE_COOLDOWN_HOURS = 12


def nudge_waiting_for_pics(shift, actor=None, force=False):
    """Organizer chase: message the host family what is missing.

    Goes through the same policy-checked _notify_family path as every
    shift message (opt-out/unknown/minor blocked + logged, adult
    contact, secure upload link for phone-only families). On
    staging/local the send is forced to the console provider, so the
    nudge is a simulation/console notification and no real WhatsApp
    can leave while templates are in review. A 12-hour cooldown
    (force=True overrides) stops accidental double-nudges.
    Returns (notification_log_or_None, checklist).
    """
    shift = primary_of(shift)
    if shift.lifecycle_stage != Shift.Stage.WAITING_FOR_PICS:
        raise ValueError("This Signup does not need pics or details.")
    cook = slot_family(shift, "cook")
    if cook is None:
        raise ValueError(
            "No host family is assigned, so there is nobody to nudge. "
            "Record a host cancel / no-show instead.")
    checklist = waiting_for_pics_checklist(shift)
    if checklist["ready"]:
        raise ValueError(
            "Nothing is missing: pics, attendees, meal, meals and "
            "family name are all in. Confirm it ready for post.")
    previous = last_nudge_at(shift)
    if previous is not None and not force and (
            timezone.now() - previous).total_seconds() < \
            NUDGE_COOLDOWN_HOURS * 3600:
        raise ValueError(
            f"Already nudged at {previous:%b %d, %I:%M %p}. "
            "Nudge again only if the family asked or it is urgent.")
    labels = {i["key"]: i["label"].lower() for i in checklist["items"]}
    missing_text = ", ".join(labels[k] for k in checklist["missing"])
    places = ", ".join(g.shelter.name for g in grouped_shifts(shift))
    body = (
        f"Namaste! Thank you for cooking for {places} on "
        f"Signup {shift.date:%b %d}. To share the thank-you post we "
        f"still need: {missing_text}. Please open Annalakshmi (or "
        f"your secure link) and add them when you can. Thank you!")
    from apps.communications.providers import force_console_whatsapp

    def _send():
        return _notify_family(
            cook, "", body,
            reference_id=shift.id, program=shift.shelter.program,
            template_kind="signup_pics_needed", shift=shift,
            reference_type="waiting_for_pics_nudge")

    if getattr(settings, "APP_ENVIRONMENT", "") in ("staging", "local"):
        with force_console_whatsapp():
            log = _send()
    else:
        log = _send()
    if log is None:
        raise ValueError(
            "The host family has no adult phone number on file, so "
            "no nudge could be sent. Add a number or contact them "
            "directly.")
    return log, checklist


# --- Signup exceptions (O11b): host cancel / no-show / closure -----

EXCEPTION_KINDS = ("host_cancel", "no_show", "shelter_closure")


CLOSURE_NOTE = re.compile(r"\[\d{4}-\d{2}-\d{2} shelter_closure\b")


def _append_note(obj, kind, note, actor):
    """Add a dated line to the notes. Volunteers read shelter notes,
    so who did it goes to the server log instead."""
    stamp = timezone.localdate().isoformat()
    line = f"[{stamp} {kind}] {str(note or '').strip()}".strip()
    obj.notes = (obj.notes + "\n" + line).strip() if obj.notes else line
    if actor is not None:
        # Warning level: the server does not output info lines.
        logger.warning("%s on %s %s by user %s", kind,
                       obj._meta.model_name, obj.pk, actor.pk)


def _cancel_party_and_run(shift):
    for party in shift.parties.all():
        if party.status != CookingParty.Status.CANCELLED:
            party.join_requests.filter(
                status__in=["pending", "accepted"]).update(
                status=JoinRequest.Status.CANCELLED)
            party.status = CookingParty.Status.CANCELLED
            party.save(update_fields=["status", "updated_at"])
    run = DeliveryRun.objects.filter(shift=shift).first()
    if run is not None and run.status not in (
            DeliveryRun.Status.DELIVERED, DeliveryRun.Status.CONFIRMED,
            DeliveryRun.Status.CANCELLED):
        run.status = DeliveryRun.Status.CANCELLED
        run.save(update_fields=["status", "updated_at"])


def _cancel_offers(shift, notify_body=None):
    """Cancel live offers; returns notified family ids."""
    notified = set()
    for offer in shift.offers.filter(
            status__in=[ShiftOffer.Status.OFFERED,
                        ShiftOffer.Status.ACCEPTED]):
        offer.status = ShiftOffer.Status.CANCELLED
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "responded_at", "updated_at"])
        if notify_body and offer.family_id not in notified:
            _notify_family(
                offer.family, "",
                notify_body, reference_id=shift.id,
                program=shift.shelter.program,
                template_kind="signup_update", shift=shift,
                reference_type="sunday_exception")
            notified.add(offer.family_id)
    return notified


@transaction.atomic
def apply_shift_exception(shift, kind, actor=None, note=""):
    """Record one Signup exception. Returns a summary dict.

    - host_cancel (future): the host cancels the whole grouped
      Signup: group dissolves, every shelter returns to Needs a
      family, party/delivery cancelled, host notified once. A
      separate delivery family keeps its job on each shelter.
    - no_show (today/past, not yet served): whole grouped Signup
      cancelled, offers cancelled (never completed), no service
      credit. Refused once delivery/service is recorded.
    - shelter_closure: only THIS shelter's Signup is cancelled; it
      detaches from the group (detaching the primary promotes a
      linked shift, host/party/delivery carry on for the rest).
    Completed/ready Signups refuse all three: history is not rewritten.
    """
    if kind not in EXCEPTION_KINDS:
        raise ValueError(
            "kind must be host_cancel, no_show or shelter_closure.")
    shift = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    primary = primary_of(shift)
    if primary.status in (Shift.Status.COMPLETED,
                          Shift.Status.READY_FOR_POST):
        raise ValueError(
            "This Signup is already ready/completed; its history "
            "cannot be changed by an exception.")
    if shift.status == Shift.Status.CANCELLED:
        raise ValueError("This Signup is already cancelled.")
    today = timezone.localdate()
    cook = slot_family(primary, "cook")
    summary = {"kind": kind, "shift_id": str(shift.id),
               "primary_shift_id": str(primary.id),
               "family_name": cook.name if cook else None}

    if kind == "host_cancel":
        if primary.date < today:
            raise ValueError(
                "That Signup has passed. Record a no-show instead.")
        if cook is None:
            raise ValueError(
                "No host family is assigned to cancel. Assign a "
                "family, or record a shelter closure.")
        grouped = grouped_shifts(primary)
        delivery = slot_family(primary, "delivery")
        role = ("cook_delivery" if delivery is not None
                and delivery.id == cook.id else "cook")
        _dissolve_group(primary)
        for grouped_shift in grouped:
            unassign_slot(grouped_shift, role, actor=actor, notify=False)
            grouped_shift.refresh_from_db()
            _append_note(grouped_shift, kind,
                         note or f"{cook.name} cancelled.", actor)
            grouped_shift.save(update_fields=["notes", "updated_at"])
        _notify_family(
            cook, "",
            f"Update: your family is no longer assigned for "
            f"{', '.join(g.shelter.name for g in grouped)} on "
            f"{primary.date:%b %d}. Thank you for being willing "
            f"to serve.",
            reference_id=primary.id, program=primary.shelter.program,
            template_kind="signup_update", shift=primary)
        primary.refresh_from_db()
        summary["status"] = primary.status
        summary["lifecycle_stage"] = primary.lifecycle_stage
        summary["shift_ids"] = [str(g.id) for g in grouped]
        return summary

    if kind == "no_show":
        if primary.date > today:
            raise ValueError(
                "That Signup is still ahead. Record a host cancel "
                "instead, so another family can take it.")
        if cook is None:
            raise ValueError(
                "No host family was assigned, so this is not a "
                "no-show. Record a shelter closure to cancel it.")
        grouped = grouped_shifts(primary)
        if ServiceRecord.objects.filter(shift__in=grouped).exists() or \
                DeliveryRun.objects.filter(
                    shift__in=grouped,
                    status__in=[DeliveryRun.Status.DELIVERED,
                                DeliveryRun.Status.CONFIRMED]).exists():
            raise ValueError(
                "Delivery/service is already recorded for this "
                "Sunday, so it cannot be a no-show.")
        _cancel_party_and_run(primary)
        _dissolve_group(primary)
        for grouped_shift in grouped:
            _cancel_offers(grouped_shift)  # organizer follows up
            grouped_shift.status = Shift.Status.CANCELLED
            grouped_shift.cancellation_source = "organizer"
            grouped_shift.cancelled_at = timezone.now()
            _append_note(grouped_shift, kind,
                         note or f"{cook.name} did not show.", actor)
            grouped_shift.save(update_fields=[
                "status", "cancellation_source", "cancelled_at",
                "notes", "updated_at"])
        summary.update(status=Shift.Status.CANCELLED,
                       lifecycle_stage=Shift.Stage.CANCELLED,
                       shift_ids=[str(g.id) for g in grouped])
        return summary

    # shelter_closure: this shelter only; the group carries on.
    was_grouped = is_grouped(shift)
    if was_grouped:
        detach_shift(shift)
        shift.refresh_from_db()
    notified = _cancel_offers(
        shift,
        notify_body=(
            f"{shift.shelter.name} is closed on Sunday "
            f"{shift.date:%b %d}, so cooking is cancelled. Thank "
            f"you for being willing to serve; we will offer another "
            f"Signup soon."))
    if not was_grouped:
        _cancel_party_and_run(shift)
    shift.applications.filter(status="pending").update(
        status="rejected",
        rejection_reason="Shelter closed that Signup.")
    shift.status = Shift.Status.CANCELLED
    shift.cancellation_source = "organizer"
    shift.cancelled_at = timezone.now()
    _append_note(shift, kind,
                 note or f"{shift.shelter.name} closed.", actor)
    shift.save(update_fields=[
        "status", "cancellation_source", "cancelled_at",
        "notes", "updated_at"])
    summary.update(status=shift.status,
                   lifecycle_stage=shift.lifecycle_stage,
                   families_notified=len(notified))
    return summary


@transaction.atomic
def close_shelter(shelter, actor=None, note="", cancel_upcoming=True,
                  deactivate=True):
    """Shelter closure/renovation: cancel upcoming unserved Signups
    (families notified), optionally deactivate the shelter so it
    disappears from signup/scheduling until reopened in Edit shelter.
    Past/completed Signups and history are untouched."""
    from apps.shelters.models import Shelter

    shelter = Shelter.objects.select_for_update().select_related(
        "program").get(pk=shelter.pk)
    cancelled = []
    if cancel_upcoming:
        upcoming = Shift.objects.filter(
            shelter=shelter, date__gte=timezone.localdate()).exclude(
            status__in=[Shift.Status.CANCELLED, Shift.Status.COMPLETED,
                        Shift.Status.READY_FOR_POST]).order_by("date")
        for shift in upcoming:
            apply_shift_exception(shift, "shelter_closure",
                                  actor=actor, note=note)
            cancelled.append(str(shift.id))
        # Marks these apart from a single cancelled date, so that
        # Generate can bring them back once the shelter reopens.
        Shift.objects.filter(pk__in=cancelled).update(
            cancel_reason=Shift.CancelReason.SHELTER_CLOSED)
    if deactivate and shelter.is_active:
        shelter.is_active = False
    _append_note(shelter, "shelter_closure",
                 note or "Shelter closed.", actor)
    shelter.save(update_fields=["is_active", "notes", "updated_at"])
    return {"shelter_id": str(shelter.id), "shelter_name": shelter.name,
            "is_active": shelter.is_active,
            "cancelled_shift_ids": cancelled,
            "cancelled_count": len(cancelled)}


# --- UX batch Dec 23: offer expiry, organizer offer actions, join
# withdraw, mark ready without pics. ---
OFFER_EXPIRY_DAYS = 3


def offer_expires_at(offer):
    if offer.expires_at:
        return offer.expires_at
    return invite_expires_at(offer.shift, offered_at=offer.offered_at)


def withdraw_offer(offer):
    """Organizer withdraws a pending offer; family is told plainly."""
    if offer.status != ShiftOffer.Status.OFFERED:
        raise ValueError("Only a waiting offer can be withdrawn.")
    offer.status = ShiftOffer.Status.CANCELLED
    offer.terminal_reason = ShiftOffer.TerminalReason.CANCELLED
    offer.responded_at = timezone.now()
    offer.save(update_fields=["status", "terminal_reason",
                              "responded_at", "updated_at"])
    shift = offer.shift
    if not shift.offers.filter(status=ShiftOffer.Status.ACCEPTED).exists():
        shift.status = Shift.Status.OPEN
        shift.save(update_fields=["status", "updated_at"])
    try:
        notify_family(
            offer.family,
            f"The Signup offer for {shift.shelter.name} on "
            f"{shift.date:%b %d} was withdrawn by an organizer. "
            "Thank you for being willing to serve.",
            program=shift.shelter.program, reference_id=offer.id,
            shift=shift)
    except Exception:
        pass
    return offer


def nudge_offer(offer):
    """Remind the invited family (organizer nudge). Same channels
    and template fallback as the invite itself."""
    if offer.status != ShiftOffer.Status.OFFERED:
        raise ValueError("Only a waiting offer can be nudged.")
    return send_invite_notification(offer, reminder=True)




@transaction.atomic
def mark_ready_without_pics(shift, actor, reason, family_name=""):
    """Organizer moves Waiting -> Ready for post without pics, with
    a required reason kept on the Signup notes for audit."""
    shift = primary_of(shift)
    reason = str(reason or "").strip()
    if not reason:
        raise ValueError("Give a reason for marking ready without pics.")
    _apply_family_name(shift, family_name)
    if _placeholder_family(shift):
        raise ValueError(
            "Add the host family's real name first (family_name).")
    if shift.lifecycle_stage != Shift.Stage.WAITING_FOR_PICS:
        raise ValueError("This Signup does not need pics or details.")
    note = f"Ready without pics: {reason}"
    shift.notes = (f"{shift.notes}\n{note}".strip()
                   if shift.notes else note)
    if not (shift.host_attendees or "").strip():
        cook = slot_family(shift, "cook")
        from apps.core.utils import display_name
        shift.host_attendees = display_name(cook.name) if cook else ""
    if not (shift.host_meal or "").strip():
        shift.host_meal = ", ".join(
            m.name for m in shift.menu_items.all()) or "a fresh meal"
    if not shift.host_meals_count:
        shift.host_meals_count = sum(
            g.meals_needed for g in grouped_shifts(shift))
    shift.host_submitted_at = timezone.now()
    shift.host_submitted_by = actor
    shift.status = Shift.Status.READY_FOR_POST
    if not shift.completion_source:
        shift.completion_source = "organizer"
        shift.completion_at = timezone.now()
    shift.save(update_fields=[
        "notes", "host_attendees", "host_meal", "host_meals_count",
        "host_submitted_at", "host_submitted_by", "status",
        "completion_source", "completion_at", "updated_at"])
    _propagate_status(shift)
    record_unconfirmed_delivery(shift, shift.host_meals_count)
    notify_organizers(
        shift.shelter.program,
        f"{shift.shelter.name} on {shift.date:%b %d} was marked "
        f"ready for post without pictures. Reason: {reason}",
        actor=actor, shelters=[shift.shelter],
        reference_type="shift", reference_id=shift.id,
        dedupe_prefix=f"ready_without_pics:{shift.id}")
    cook = slot_family(shift, "cook")
    if cook is not None and _actor_family_id(actor) != cook.id:
        notify_family(
            cook,
            f"Your Signup for {shift.shelter.name} on "
            f"{shift.date:%b %d} is ready for the thank-you post. "
            "Thank you for serving.",
            program=shift.shelter.program, reference_id=shift.id,
            shift=shift, reference_type="shift",
            dedupe_key=f"ready_without_pics_host:{shift.id}")
    from . import feed
    from .models import FeedEvent

    feed.emit_thank_you(shift, FeedEvent.Kind.THANK_YOU_READY,
                        actor=actor)
    return shift


# --- Complete Signup (Kamal, Dec 30 2026) -----------------------
# One action: host OKs delivery + pics + volunteers in one sheet;
# everything else defaults. Completion -> Ready for post; the
# organizer thank-you post is the last action. The day after
# service the app auto-closes a host-served Signup itself
# (pics never block), visibly labelled
# as an app action. Money is never auto-completed.

def history_next_action(shift, *, is_host=False, is_organizer=False,
                        today=None):
    """The one primary action a history row may offer this viewer
    (Kamal, Dec 31 2026). Server decides with the same permissions
    as the endpoints, so the app never shows a button that 403s:
    complete = host family or organizer once the date has arrived
    and the Signup is still waiting (POST shifts/<id>/complete/);
    review thank-you = organizer only, Ready for post
    (shifts/<id>/post/). Everything else is label + View details.
    """
    primary = primary_of(shift)
    stage = primary.lifecycle_stage
    if stage == Shift.Stage.READY_FOR_POST:
        return "review_thank_you" if is_organizer else None
    today = today or timezone.localdate()
    if not (is_host or is_organizer):
        return None
    if (primary.date <= today
            and stage in (Shift.Stage.WAITING_FOR_PICS,
                          Shift.Stage.CONFIRMED)
            and slot_family(primary, "cook") is not None):
        return "complete_signup"
    return None


def live_replacement_request(shift):
    """Open/claimed substitute request on the primary, or None."""
    primary = primary_of(shift)
    return (ReplacementRequest.objects.filter(
        shift__in=grouped_shifts(primary),
        status__in=[ReplacementRequest.Status.OPEN,
                    ReplacementRequest.Status.CLAIMED])
        .select_related("requested_by_family", "claimed_by_family")
        .order_by("-created_at").first())


def replacement_summary(shift, *, viewer_family=None,
                        is_organizer=False, show_test=False):
    """Substitute state for Ring 2/3 viewers (Kamal, Jan 1 2027).

    Browsing volunteers (Ring 1) get None: who is looking and who
    offered is team coordination. Claimant name only for the
    requesting family and organizers. Test families scrubbed
    unless debug ON or it is the viewer's own family.
    """
    req = live_replacement_request(shift)
    if req is None:
        return None
    primary = primary_of(shift)
    viewer_id = viewer_family.id if viewer_family else None
    is_requester = viewer_id == req.requested_by_family_id
    is_team = viewer_id in {f.id for f in team_families(primary)}
    if not (is_requester or is_team or is_organizer):
        return None
    if (req.requested_by_family.is_demo and not show_test
            and not is_requester):
        return None
    claimant = req.claimed_by_family
    claimant_name = None
    if claimant is not None and (is_requester or is_organizer) \
            and not (claimant.is_demo and not show_test
                     and claimant.id != viewer_id):
        claimant_name = claimant.name
    return {
        "id": str(req.id),
        "status": req.status,
        "role": req.role,
        "requested_by_family_id": str(req.requested_by_family_id),
        "requested_by_family_name": req.requested_by_family.name,
        "claimant_family_name": claimant_name,
        "asked_count": len(req.candidate_family_ids or []),
        "requested_at": req.created_at.isoformat(),
        "is_mine": bool(is_requester),
    }


def signup_action_items(shift, *, viewer_family=None,
                        is_organizer=False, today=None,
                        show_test=False):
    """Needs-attention flags for Home hero + detail landing.

    Server-computed, role-scoped, one vocabulary everywhere
    (Kamal, Jan 1 2027): open roles, substitute, menu, supplies,
    pics/complete, thank-you post. Each item deep-links via its
    section key. Urgent first.
    """
    primary = primary_of(shift)
    if primary.status == Shift.Status.CANCELLED:
        return []
    today = today or timezone.localdate()
    viewer_id = viewer_family.id if viewer_family else None
    cook = slot_family(primary, "cook")
    delivery = slot_family(primary, "delivery")
    is_host = bool(viewer_id and cook and viewer_id == cook.id)
    is_team = viewer_id in {f.id for f in team_families(primary)}
    items = []

    def add(kind, label, section, severity="normal"):
        items.append({"kind": kind, "label": label,
                      "section": section, "severity": severity})

    summary = replacement_summary(
        primary, viewer_family=viewer_family,
        is_organizer=is_organizer, show_test=show_test)
    if summary and primary.date >= today:
        if summary["status"] == "claimed" and (
                summary["is_mine"] or is_organizer):
            name = summary["claimant_family_name"] or "A family"
            add("substitute_offer",
                f"{name} offered — confirm substitute",
                "substitute", "urgent")
        elif summary["is_mine"]:
            add("substitute_looking",
                "Looking for a substitute", "substitute", "urgent")
        elif is_organizer:
            add("substitute_looking",
                f"{summary['requested_by_family_name']} is looking "
                "for a substitute", "substitute", "urgent")
    stage = primary.lifecycle_stage
    if primary.date <= today and stage == Shift.Stage.WAITING_FOR_PICS \
            and (is_host or is_organizer):
        add("pics", "Complete your Signup — pics needed",
            "complete", "urgent")
    if stage == Shift.Stage.READY_FOR_POST and is_organizer:
        add("post", "Thank-you post ready", "post", "urgent")
    if primary.date >= today and (is_team or is_organizer):
        if cook is None:
            add("open_role", "Host needed", "people")
        if delivery is None and cook is not None:
            add("open_role", "Delivery needed", "people")
        if cook is not None and (is_host or is_organizer) \
                and primary.menu_mode != "outside_app" \
                and not (primary.menu_text or "").strip() \
                and not primary.menu_items.all():
            add("menu", "Menu not chosen yet", "menu")
        if primary.menu_mode == "in_app" or primary.supply_list:
            lines = supplies_checklist(primary)
            unclaimed = [ln for ln in lines
                         if not ln.get("claims")
                         and not ln.get("checked")]
            if lines and unclaimed:
                add("supplies",
                    f"Supplies: {len(unclaimed)} of {len(lines)} "
                    "still unclaimed", "menu")
    items.sort(key=lambda i: 0 if i["severity"] == "urgent" else 1)
    return items


ROW_AREAS = ("people", "shelters", "menu_supplies", "cooking",
             "delivery", "pics", "wrap_up")


def signup_row_status(shift, *, viewer_family=None,
                      is_organizer=False, today=None,
                      show_test=False):
    """One status per Signup detail row (Kamal, Jan 1 2027 v2/v3).

    Only a host and a shelter are required. An optional area the
    host never opted into is ``ok`` with the assumption stated
    ("Host delivering", "Host arranging outside the app", "No
    pics — host's choice"); ``attention``/``blocking`` mean only
    the host is missing or an opt-in is unfinished (substitute
    search, delivery help opened and unfilled, supplies list
    posted and unclaimed, pickup others depend on unset). Pics
    never block. ``not_yet`` is the grey clock for areas whose
    time has not come (pics/wrap-up before service, cancelled).
    Viewer-scoped like signup_action_items: substitute detail is
    Ring 2/3, summaries carry no addresses, handles, phones, or
    family names (shelter names are Ring 1).
    """
    primary = primary_of(shift)
    today = today or timezone.localdate()
    days_until = (primary.date - today).days
    if primary.status == Shift.Status.CANCELLED:
        return {area: {"status": "not_yet", "summary": "Cancelled"}
                for area in ROW_AREAS}
    cook = slot_family(primary, "cook")
    delivery = slot_family(primary, "delivery")
    contributors = contributor_families(primary)
    grouped = grouped_shifts(primary)
    total_meals = sum(g.meals_needed for g in grouped)
    rows = {}

    def row(area, status, summary):
        rows[area] = {"status": status, "summary": summary}

    # People & roles: missing host is the one always-blocking row.
    summary = replacement_summary(
        primary, viewer_family=viewer_family,
        is_organizer=is_organizer, show_test=show_test)
    if cook is None:
        row("people", "blocking", "No host yet")
    elif summary and days_until >= 0:
        urgent = days_until <= 2
        if summary["status"] == "claimed" and (
                summary["is_mine"] or is_organizer):
            row("people", "blocking" if urgent else "attention",
                "Substitute offered — confirm")
        else:
            row("people", "blocking" if urgent else "attention",
                "Looking for a substitute")
    else:
        parts = ["Host + delivery set"
                 if delivery is not None and delivery.id != cook.id
                 else "Host set"]
        if contributors:
            parts.append(
                f"{len(contributors)} contributor"
                + ("s" if len(contributors) != 1 else ""))
        row("people", "ok", " · ".join(parts))

    # Shelters: required, and present by construction.
    if len(grouped) == 1:
        row("shelters", "ok",
            f"{primary.shelter.name} · {total_meals} meals")
    else:
        row("shelters", "ok",
            f"{len(grouped)} shelters · {total_meals} meals total")

    # Menu & supplies: text box + host supply lines, both
    # optional. Unset = host arranging outside the app.
    menu_text = (primary.menu_text or "").strip()
    menu_label = menu_text.splitlines()[0].strip() if menu_text else ""
    if not menu_label and primary.menu_mode == "in_app":
        menu_label = ", ".join(
            m.name for m in primary.menu_items.all())
    supply_labels = [str(x).strip() for x in (primary.supply_list or [])
                     if str(x).strip()]
    if supply_labels:
        lines = [ln for ln in supplies_checklist(primary)
                 if ln.get("kind") == "custom"]
    elif not menu_text and primary.menu_mode == "in_app":
        # Legacy catalog Signup: recipe lines are the posted list
        # (packing lines are generated, never a host opt-in).
        lines = [ln for ln in supplies_checklist(primary)
                 if ln.get("kind") in ("ingredient", "supply")]
    else:
        lines = []
    claimed = [ln for ln in lines
               if ln.get("claims") or ln.get("checked")]
    if lines and len(claimed) < len(lines) and days_until >= 0:
        supplies_label = (f"supplies {len(claimed)} of "
                          f"{len(lines)} claimed")
        blocking = not claimed and days_until <= 1
        row("menu_supplies",
            "blocking" if blocking else "attention",
            f"{menu_label} · {supplies_label}" if menu_label
            else supplies_label.capitalize())
    elif menu_label:
        label = menu_label
        if lines:
            label += (f" · supplies {len(claimed)} of "
                      f"{len(lines)} claimed")
        row("menu_supplies", "ok", label)
    elif lines:
        row("menu_supplies", "ok",
            f"Supplies {len(claimed)} of {len(lines)} claimed")
    else:
        row("menu_supplies", "ok", "Host arranging outside the app")

    # Cooking: at host home unless the host said otherwise. Only
    # a separate delivery family depending on an unset pickup
    # time makes this an opt-in to-do; place/time stay Ring 2.
    cooking_label = ("At host home"
                     if primary.cooking_location_type != "other"
                     else "Cooking at another place")
    if (cook is not None and delivery is not None
            and delivery.id != cook.id
            and not primary.pickup_time and days_until >= 0):
        row("cooking", "attention", "Pickup time not set")
    else:
        row("cooking", "ok", cooking_label)

    # Delivery: host delivers unless delivery help was opened
    # (help needed + role open) and nobody has taken it; the
    # fallback is stated, never silent.
    if delivery is not None and cook is not None \
            and delivery.id == cook.id:
        row("delivery", "ok", "Host delivering")
    elif delivery is not None:
        row("delivery", "ok", "Delivery set")
    elif cook is None:
        row("delivery", "not_yet", "Waiting for a host")
    elif (primary.delivery_help_needed and primary.delivery_open
            and days_until >= 0):
        if days_until <= 2:
            row("delivery", "blocking",
                "Delivery help needed — host delivers if "
                "nobody joins")
        else:
            row("delivery", "attention", "Delivery help open")
    else:
        row("delivery", "ok", "Host delivering")

    # Pics: a choice, not a debt. Never attention/blocking.
    photos = list(primary.photos.all())
    consented = sum(1 for p in photos if p.consent_confirmed)
    if photos:
        row("pics", "ok",
            f"{len(photos)} pic{'s' if len(photos) != 1 else ''} · "
            f"{consented} with consent")
    elif days_until > 0:
        row("pics", "not_yet", "Optional — add after service")
    else:
        row("pics", "ok", "No pics — host's choice")

    # Wrap up: auto-closes after service when a host served;
    # thank-you posting is the organizer's opt-in queue.
    stage = primary.lifecycle_stage
    if stage == Shift.Stage.COMPLETED:
        row("wrap_up", "ok", "Completed")
    elif stage == Shift.Stage.READY_FOR_POST:
        row("wrap_up",
            "attention" if is_organizer else "ok",
            "Ready for thank-you post")
    elif cook is None:
        if days_until >= 0:
            row("wrap_up", "not_yet", "Waiting for a host")
        else:
            row("wrap_up", "blocking", "No host — cannot close")
    elif days_until > 0:
        row("wrap_up", "not_yet",
            f"Auto-closes after {primary.date:%b} {primary.date.day}")
    elif days_until == 0:
        row("wrap_up", "not_yet", "Auto-closes after service")
    else:
        row("wrap_up", "attention", "Ready to wrap up")
    return {area: rows[area] for area in ROW_AREAS}


@transaction.atomic
def complete_signup(shift, actor=None, source="host",
                    absent_member_ids=(), today=None):
    """Close a Signup with defaults. Pics never block (Kamal,
    Jan 1 2027): consented pics -> Ready for post (organizer
    thank-you queue); no pics -> Completed, no queue, no chase.
    source: "host" / "organizer" / "app" (auto-close the day
    after service when a host served; no host tap required).
    absent_member_ids: team members the host unchecked in the
    volunteers review; their hours are removed, family credit
    and roles stay. Idempotent: already Ready/Completed returns
    unchanged and is never relabelled."""
    if source not in ("host", "organizer", "app"):
        raise ValueError("Unknown completion source.")
    primary = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(
        pk=primary_of(shift).pk)
    if primary.status in (Shift.Status.READY_FOR_POST,
                          Shift.Status.COMPLETED):
        return primary
    if primary.status == Shift.Status.CANCELLED:
        raise ValueError("This Signup is cancelled.")
    today = today or timezone.localdate()
    if primary.date > today:
        raise ValueError(
            "This Signup has not happened yet; it can be "
            "completed on or after its date.")
    cook = slot_family(primary, "cook")
    if cook is None:
        raise ValueError(
            "No host family is on this Signup, so there is "
            "nobody to complete it for.")
    has_pics = primary.photos.filter(
        consent_confirmed=True).exists()
    if has_pics and _placeholder_family(primary):
        raise ValueError(
            "Add the host family's real name first, so the "
            "thank-you post does not say 'My family'.")
    grouped = grouped_shifts(primary)
    now = timezone.now()
    if primary.menu_mode == Shift.MenuMode.UNSET:
        primary.menu_mode = Shift.MenuMode.OUTSIDE_APP
    if not (primary.host_meal or "").strip():
        primary.host_meal = ", ".join(
            m.name for m in primary.menu_items.all())
    if not (primary.host_attendees or "").strip():
        from apps.core.utils import display_name
        primary.host_attendees = ", ".join(
            display_name(fam.name) for fam in team_families(primary)
            if not is_placeholder_family_name(fam.name))
    if not primary.host_meals_count:
        primary.host_meals_count = sum(
            g.meals_needed for g in grouped)
    primary.host_submitted_at = primary.host_submitted_at or now
    if actor is not None:
        primary.host_submitted_by = actor
    final_status = (Shift.Status.READY_FOR_POST if has_pics
                    else Shift.Status.COMPLETED)
    primary.status = final_status
    primary.completion_source = source
    primary.completion_at = now
    primary.save(update_fields=[
        "menu_mode", "host_meal", "host_attendees",
        "host_meals_count", "host_submitted_at",
        "host_submitted_by", "status", "completion_source",
        "completion_at", "updated_at"])
    Shift.objects.filter(pk__in=[g.pk for g in grouped]).exclude(
        pk=primary.pk).update(
        status=final_status,
        completion_source=source, completion_at=now,
        updated_at=now)
    SupplyClaim.objects.filter(
        shift=primary, status=SupplyClaim.Status.CLAIMED).update(
        status=SupplyClaim.Status.CLOSED_HOST_PROVIDED,
        updated_at=now)
    ShiftOffer.objects.filter(
        shift__in=grouped,
        status=ShiftOffer.Status.OFFERED).update(
        status=ShiftOffer.Status.EXPIRED,
        terminal_reason=ShiftOffer.TerminalReason.CANCELLED,
        responded_at=now, updated_at=now)
    ReplacementRequest.objects.filter(
        shift__in=grouped,
        status__in=[ReplacementRequest.Status.OPEN,
                    ReplacementRequest.Status.CLAIMED]).update(
        status=ReplacementRequest.Status.CANCELLED,
        updated_at=now)
    if slot_family(primary, "delivery") is None:
        run = DeliveryRun.objects.filter(shift=primary).first()
        if run is None:
            # Planned, so record_unconfirmed_delivery marks it
            # delivered and credits the team in one path.
            DeliveryRun.objects.create(
                shift=primary, family=cook,
                status=DeliveryRun.Status.PLANNED,
                meals_delivered=primary.host_meals_count,
                notes="Host delivered (no delivery person).")
    record_unconfirmed_delivery(primary, primary.host_meals_count)
    absent = [str(m) for m in (absent_member_ids or [])]
    if absent:
        from apps.families.models import FamilyMember, VolunteerHours, VolunteerHoursChange
        team_ids = [fam.id for fam in team_families(primary)]
        members = list(FamilyMember.objects.filter(
            pk__in=absent, family_id__in=team_ids))
        host_members = [m for m in members
                        if m.family_id == cook.id]
        if host_members and len(host_members) >= cook.members.count():
            raise ValueError(
                "At least one host family member must stay "
                "checked as attending.")
        for entry in VolunteerHours.objects.filter(
                shift=primary, member__in=members).exclude(
                status=VolunteerHours.Status.REJECTED):
            old = entry.status
            entry.status = VolunteerHours.Status.REJECTED
            entry.save(update_fields=["status", "updated_at"])
            VolunteerHoursChange.objects.create(
                entry=entry, changed_by=actor,
                old_hours=entry.hours, new_hours=entry.hours,
                old_status=old, new_status=entry.status,
                reason="Marked absent at Signup completion")
    places = ", ".join(g.shelter.name for g in grouped)
    if source == "app":
        body = (
            f"{places} on {primary.date:%b %d} was "
            "auto-closed by the app after the service day"
            + (" and is ready for the thank-you post."
               if has_pics else
               ". No pics, so no thank-you post is queued."))
    else:
        body = (
            f"{cook.name} completed the Signup for {places} on "
            f"{primary.date:%b %d}."
            + (" It is ready for the thank-you post."
               if has_pics else
               " No pics, so no thank-you post is queued."))
    notify_organizers(
        primary.shelter.program, body, actor=actor,
        shelters=[g.shelter for g in grouped],
        reference_type="shift", reference_id=primary.id,
        dedupe_prefix=f"complete_signup:{primary.id}")
    from . import feed
    from .models import FeedEvent

    if has_pics:
        feed.emit_thank_you(primary, FeedEvent.Kind.THANK_YOU_READY,
                            actor=actor)
    return primary


def auto_complete_past_signups(today=None, dry_run=False):
    """Auto-close: the day after service, a Signup with a host
    closes itself (pics -> thank-you queue, no pics ->
    Completed). No host tap required; a still-open substitute
    search closes with it (host of record served). Already
    Ready/Completed/cancelled and no-host Signups
    (auto-cancel's job) are untouched. Idempotent."""
    today = today or timezone.localdate()
    cutoff = today - timedelta(days=AUTO_COMPLETE_AFTER_DAYS)
    candidates = (Shift.objects.filter(
        primary_shift__isnull=True, date__lte=cutoff,
        status__in=[Shift.Status.OPEN, Shift.Status.OFFERED,
                    Shift.Status.ASSIGNED,
                    Shift.Status.WAITING_FOR_PICS])
        .select_related("shelter", "shelter__program")
        .order_by("date", "shelter__name"))
    completed = []
    for shift in candidates:
        if slot_family(shift, "cook") is None:
            continue
        if _placeholder_family(shift):
            continue
        if dry_run:
            completed.append(str(shift.id))
            continue
        try:
            complete_signup(shift, actor=None, source="app",
                            today=today)
        except ValueError:
            logger.exception(
                "auto-complete skipped shift %s", shift.id)
            continue
        completed.append(str(shift.id))
    return {"completed": completed, "dry_run": dry_run}


@transaction.atomic
def undo_auto_completion(shift, actor=None):
    """Organizer correction: an auto-completed Signup that did
    not happen goes back to Details needed; credit/hours are
    reversed, audit note kept. Only before the thank-you post."""
    primary = Shift.objects.select_for_update().get(
        pk=primary_of(shift).pk)
    if primary.completion_source != "app" or primary.status not in (
            Shift.Status.READY_FOR_POST, Shift.Status.COMPLETED):
        raise ValueError(
            "Only an auto-closed Signup can be undone, and only "
            "before the thank-you post.")
    grouped = grouped_shifts(primary)
    ServiceRecord.objects.filter(shift__in=grouped).delete()
    ShiftOffer.objects.filter(
        shift__in=grouped,
        status=ShiftOffer.Status.COMPLETED).update(
        status=ShiftOffer.Status.ACCEPTED, updated_at=timezone.now())
    DeliveryRun.objects.filter(
        shift=primary,
        status=DeliveryRun.Status.DELIVERED).update(
        status=DeliveryRun.Status.PLANNED, delivered_at=None,
        updated_at=timezone.now())
    _append_note(primary, "undo_auto_completion",
                 "Organizer undid the app auto-completion; "
                 "service did not happen as assumed.", actor)
    primary.status = Shift.Status.WAITING_FOR_PICS
    primary.completion_source = ""
    primary.completion_at = None
    primary.host_submitted_at = None
    primary.host_submitted_by = None
    primary.save(update_fields=[
        "status", "completion_source", "completion_at",
        "host_submitted_at", "host_submitted_by", "notes",
        "updated_at"])
    Shift.objects.filter(pk__in=[g.pk for g in grouped]).exclude(
        pk=primary.pk).update(
        status=Shift.Status.WAITING_FOR_PICS,
        completion_source="", completion_at=None,
        updated_at=timezone.now())
    return primary


# --- Daily invite-engine cron: expire day-3 invites, remind
# day 1/day 2, top up to 3 pending per future no-host Signup.
# Run by `python manage.py run_auto_scheduling` daily. ---

def _notify_organizers_invite_expired(offer):
    """Organizer alert when an invite expires (inbox+push,
    WhatsApp when organizer_alert is configured)."""
    try:
        shift = primary_of(offer.shift)
        notify_organizers(
            shift.shelter.program,
            f"{offer.family.name} did not reply to the invite "
            f"for {shift.shelter.name} on {shift.date:%b %d} "
            "within 3 days, so it was cancelled. The next family "
            "is invited automatically if volunteer invitations are on.",
            shelters=[shift.shelter], reference_type="shift_offer",
            reference_id=offer.id,
            dedupe_prefix=f"invite_expired:{offer.id}")
        # The family hears it too (inbox+push; WhatsApp if eligible).
        notify_family(
            offer.family,
            f"Your invite to serve for {shift.shelter.name} on "
            f"{shift.date:%b %d} expired because we did not hear "
            "back in 3 days. Other Signups are open in the app.",
            program=shift.shelter.program, reference_id=offer.id,
            shift=shift, reference_type="shift_offer",
            dedupe_key=f"invite_expired_family:{offer.id}")
    except Exception:
        logger.exception("organizer invite-expired alert failed")

def expire_stale_offers(now=None, today=None):
    """Expire pending invites at day 3 (or Signup date if sooner);
    notify organizers; reopen Signups with no live invite/team.
    Returns count. The daily run then tops up the next family in
    the same pass."""
    now = now or timezone.now()
    today = today or timezone.localdate()
    candidates = (ShiftOffer.objects.filter(
        status=ShiftOffer.Status.OFFERED)
        .select_related("shift", "shift__shelter", "family"))
    stale = [o for o in candidates
             if o.shift.date < today or offer_expires_at(o) <= now]
    for offer in stale:
        offer.status = ShiftOffer.Status.EXPIRED
        offer.terminal_reason = ShiftOffer.TerminalReason.EXPIRED
        offer.responded_at = now
        offer.save(update_fields=["status", "terminal_reason",
                                  "responded_at", "updated_at"])
        _notify_organizers_invite_expired(offer)
        shift = primary_of(offer.shift)
        if shift.status == Shift.Status.OFFERED and not shift.offers.filter(
                status__in=[ShiftOffer.Status.OFFERED,
                            ShiftOffer.Status.ACCEPTED]).exists():
            shift.status = Shift.Status.OPEN
            shift.save(update_fields=["status", "updated_at"])
    return len(stale)


def remind_waiting_offers(today=None, now=None):
    """Day-1 and day-2 invite reminders, deduped by reminders_sent
    (max 2). Returns count sent (console mode logs only)."""
    today = today or timezone.localdate()
    now = now or timezone.now()
    sent = 0
    waiting = (ShiftOffer.objects.filter(
        status=ShiftOffer.Status.OFFERED, shift__date__gte=today,
        reminders_sent__lt=len(INVITE_REMINDER_DAYS))
        .select_related("shift", "shift__shelter", "family"))
    for offer in waiting:
        due_day = INVITE_REMINDER_DAYS[offer.reminders_sent or 0]
        if now < offer.offered_at + timedelta(days=due_day):
            continue
        if offer_expires_at(offer) <= now:
            continue
        if offer.last_offer_reminder_at and \
                offer.last_offer_reminder_at.date() == now.date():
            continue
        try:
            send_invite_notification(offer, reminder=True)
        except Exception:
            continue
        offer.last_offer_reminder_at = now
        offer.reminders_sent = (offer.reminders_sent or 0) + 1
        offer.save(update_fields=["last_offer_reminder_at",
                                  "reminders_sent", "updated_at"])
        sent += 1
    return sent



def auto_cancel_past_unfilled(today=None, dry_run=False):
    """Grace week, then cancel: past Signups (date+7 reached) with
    host or delivery still open are cancelled as a group with
    reason no_host_found / no_delivery_found. Pending invites
    expire silently (no family spam), accepted offers / party /
    delivery run / replacements cancel, no service credit, and
    organizers get ONE batched inbox summary per program.
    Recorded service / waiting / ready / completed never
    auto-cancels: those are flagged to organizers instead.
    Returns {cancelled: [ids], flagged: [ids]}."""
    today = today or timezone.localdate()
    cutoff = today - timedelta(days=AUTO_CANCEL_GRACE_DAYS)
    candidates = (Shift.objects.filter(
        primary_shift__isnull=True, date__lte=cutoff,
        status__in=[Shift.Status.OPEN, Shift.Status.OFFERED,
                    Shift.Status.ASSIGNED])
        .select_related("shelter", "shelter__program")
        .order_by("date", "shelter__name"))
    cancelled, flagged = [], []
    by_program = {}
    flagged_by_program = {}
    for shift in candidates:
        info = past_unfilled_info(shift, today=today)
        if info is None or "host" not in info["missing_roles"]:
            continue
        if info["recorded_service"]:
            flagged.append(str(shift.id))
            flagged_by_program.setdefault(
                shift.shelter.program_id, []).append(shift)
            continue
        if dry_run:
            cancelled.append(str(shift.id))
            continue
        with transaction.atomic():
            primary = Shift.objects.select_for_update().get(pk=shift.pk)
            # Re-check under lock: a late record/assign beats cancel.
            info = past_unfilled_info(primary, today=today)
            if info is None or "host" not in info["missing_roles"] \
                    or info["recorded_service"]:
                if info is not None:
                    flagged.append(str(primary.id))
                continue
            grouped = grouped_shifts(primary)
            now = timezone.now()
            ShiftOffer.objects.filter(
                shift__in=grouped,
                status=ShiftOffer.Status.OFFERED).update(
                status=ShiftOffer.Status.EXPIRED,
                terminal_reason=ShiftOffer.TerminalReason.EXPIRED,
                responded_at=now, updated_at=now)
            ShiftOffer.objects.filter(
                shift__in=grouped,
                status=ShiftOffer.Status.ACCEPTED).update(
                status=ShiftOffer.Status.CANCELLED,
                terminal_reason=ShiftOffer.TerminalReason.CANCELLED,
                responded_at=now, updated_at=now)
            ReplacementRequest.objects.filter(
                shift__in=grouped,
                status__in=[ReplacementRequest.Status.OPEN,
                            ReplacementRequest.Status.CLAIMED]).update(
                status=ReplacementRequest.Status.CANCELLED,
                updated_at=now)
            for grouped_shift in grouped:
                grouped_shift.applications.filter(
                    status="pending").update(
                    status="rejected",
                    rejection_reason="Signup auto-cancelled: "
                    "no host/delivery found.")
            _cancel_party_and_run(primary)
            for grouped_shift in grouped:
                grouped_shift.status = Shift.Status.CANCELLED
                grouped_shift.cancel_reason = info["cancel_reason"]
                grouped_shift.cancelled_at = now
                grouped_shift.cancellation_source = "app"
                _append_note(
                    grouped_shift, "auto_cancel",
                    f"No {info['missing_roles'][0]} found within "
                    f"{AUTO_CANCEL_GRACE_DAYS} days; auto-cancelled.",
                    None)
                grouped_shift.save(update_fields=[
                    "status", "cancel_reason", "cancelled_at",
                    "cancellation_source", "notes", "updated_at"])
            cancelled.append(str(primary.id))
            by_program.setdefault(
                primary.shelter.program_id, []).append(primary)
    if not dry_run:
        for shifts in by_program.values():
            program = shifts[0].shelter.program
            lines = ", ".join(
                f"{s.shelter.name} {s.date:%b %d} "
                f"({s.cancel_reason.replace('_', ' ')})"
                for s in shifts)
            try:
                notify_organizers(
                    program,
                    f"Auto-cancelled {len(shifts)} past "
                    f"{'Signup' if len(shifts) == 1 else 'Signups'} "
                    f"with no host/delivery found after "
                    f"{AUTO_CANCEL_GRACE_DAYS} days: {lines}. "
                    "Invite history is kept on each Signup.",
                    shelters=[s.shelter for s in shifts],
                    reference_type="shift",
                    reference_id=shifts[0].id,
                    dedupe_prefix=(
                        "auto_cancel_summary:"
                        + ",".join(sorted(str(s.id) for s in shifts))),
                    shift=shifts[0])
            except Exception:
                logger.exception("auto-cancel summary failed")
        for shifts in flagged_by_program.values():
            program = shifts[0].shelter.program
            lines = ", ".join(
                f"{s.shelter.name} {s.date:%b %d}" for s in shifts)
            try:
                notify_organizers(
                    program,
                    "Past Signups with service recorded but a job "
                    f"still open need organizer review (not "
                    f"auto-cancelled): {lines}.",
                    shelters=[s.shelter for s in shifts],
                    reference_type="shift",
                    reference_id=shifts[0].id,
                    dedupe_prefix=(
                        "auto_cancel_flagged:"
                        + ",".join(sorted(str(s.id) for s in shifts))),
                    shift=shifts[0])
            except Exception:
                logger.exception("auto-cancel flag failed")
    return {"cancelled": cancelled, "flagged": flagged}

def shelter_cluster(shelter):
    """The shelter cluster around `shelter`: active shelters in
    the program connected by direct 10-mile nearby links
    (connected component, name order). Shortfall alerts batch by
    cluster, not per shelter, so nearby shelters short on the
    same date produce one organizer message. A shelter without
    coordinates is its own cluster."""
    from apps.shelters.nearby import nearby_shelters

    seen, stack = {}, [shelter]
    while stack:
        current = stack.pop()
        if current.id in seen:
            continue
        seen[current.id] = current
        for neighbor in nearby_shelters(current):
            if neighbor.id not in seen:
                stack.append(neighbor)
    return sorted(seen.values(), key=lambda s: s.name)


def _shortfall_threshold(days_until):
    """Alert threshold for a Signup this many days out, or None.
    A Signup first seen inside a threshold alerts at that
    threshold; dedupe keeps it to once per threshold."""
    for threshold in sorted(AUTO_SHORTFALL_THRESHOLDS):
        if days_until <= threshold:
            return threshold
    return None


_SHORTFALL_REASON_LABELS = {
    "auto_scheduling_off": "auto off",
    "shelter_mismatch": "not mapped to cluster",
    "upcoming_signup": "upcoming Signup",
    "recent_service": "served recently",
    "pending_invite_any_source": "pending invite",
    "auto_frequency_cap": "auto invite in last 30 days",
    "decline_cooldown": "decline cooldown",
    "no_reply_cooldown": "no-reply cooldown",
    "terminal_invite": "already declined/expired here",
    "already_invited_or_team": "already invited/team here",
    "accepted_same_date": "accepted same date",
    "test_family": "test family",
    "invited_now": "invited in this run",
    "eligible_left": "eligible left",
}
# When a family is blocked for different reasons on different
# Signups in the cluster, count it once under the first reason in
# this order (most actionable / trust guard first).
_SHORTFALL_REASON_PRIORITY = (
    "pending_invite_any_source", "upcoming_signup",
    "decline_cooldown", "no_reply_cooldown", "recent_service",
    "auto_frequency_cap", "terminal_invite",
    "already_invited_or_team", "accepted_same_date",
    "auto_scheduling_off", "shelter_mismatch")


def _cluster_shortfall_reason_counts(signups, today, invited_ids):
    """{reason: count} over the program family pool for a cluster
    shortfall, each family counted once. Families invited in this
    run count as invited_now (they were eligible); eligible_left
    is families still invitable to some Signup in the cluster
    (0 when the pool is truly exhausted). Counts only, no names."""
    first = signups[0]
    ranked = rank_families(shelter=first.shelter, today=today)
    test_ids = test_family_ids([row["family"] for row in ranked])
    counts = {}
    for row in ranked:
        fam = row["family"]
        if fam.id in test_ids:
            reason = "test_family"
        elif fam.id in invited_ids:
            reason = "invited_now"
        else:
            reasons = []
            for signup in signups:
                relax = (signup.date - today).days <= AUTO_URGENCY_DAYS
                reasons.append(invite_ineligibility_reason(
                    signup, fam, auto=True, today=today,
                    urgency_relax=relax))
            if "" in reasons:
                reason = "eligible_left"
            else:
                reason = next(
                    (r for r in _SHORTFALL_REASON_PRIORITY
                     if r in reasons), reasons[0])
        counts[reason] = counts.get(reason, 0) + 1
    return counts


def _send_cluster_shortfall_alerts(shortfalls, today):
    """One organizer alert per shelter cluster + date + threshold
    for Signups still below the pending target with the pool
    exhausted. `shortfalls` rows: {shift, intent, pending,
    invited_ids}. Dedupe prefix makes repeats across daily runs
    a no-op; a new threshold (T-21 -> T-7 -> T-2) alerts again.
    Returns alerts sent (organizer notifications)."""
    groups = {}
    for row in shortfalls:
        shift = row["shift"]
        cluster = shelter_cluster(shift.shelter)
        cluster_key = str(min(s.id for s in cluster))
        threshold = _shortfall_threshold((shift.date - today).days)
        if threshold is None:
            continue
        key = (shift.shelter.program_id, cluster_key,
               shift.date, threshold)
        group = groups.setdefault(key, {
            "cluster": cluster, "threshold": threshold,
            "rows": [], "invited_ids": set()})
        group["rows"].append(row)
        group["invited_ids"].update(row["invited_ids"])
    sent = 0
    for (_program_id, cluster_key, date, threshold), group in \
            sorted(groups.items(), key=lambda item: item[0][2]):
        rows = sorted(group["rows"],
                      key=lambda r: r["shift"].shelter.name)
        signups = [r["shift"] for r in rows]
        counts = _cluster_shortfall_reason_counts(
            signups, today, group["invited_ids"])
        if counts.get("eligible_left"):
            continue  # pool not exhausted; auto can still fill
        cluster_names = ", ".join(s.name for s in group["cluster"])
        lines = []
        for row in rows:
            shift = row["shift"]
            ended = ShiftOffer.objects.filter(
                shift__in=grouped_shifts(shift),
                status__in=[ShiftOffer.Status.DECLINED,
                            ShiftOffer.Status.EXPIRED]).count()
            lines.append(
                f"{shift.shelter.name} {shift.date:%b %d}: "
                f"{row['intent']} open, {row['pending']}/"
                f"{AUTO_PENDING_TARGET} pending, {ended} "
                "declined/expired")
        reason_text = ", ".join(
            f"{_SHORTFALL_REASON_LABELS.get(reason, reason)} {count}"
            for reason, count in sorted(
                counts.items(), key=lambda item: -item[1]))
        body = (
            f"Volunteer invitations shortfall (T-{threshold} days) for "
            f"the {cluster_names} cluster: " + "; ".join(lines)
            + ". No eligible auto families left. Pool: "
            + reason_text
            + ". Please invite families manually, ask families to "
            "enable volunteer invitations, or share the Signup link.")
        first = signups[0]
        try:
            sent += notify_organizers(
                first.shelter.program, body,
                shelters=group["cluster"],
                reference_type="auto_shortfall",
                reference_id=first.id,
                dedupe_prefix=(
                    f"auto_shortfall:{first.shelter.program_id}:"
                    f"{cluster_key}:{date.isoformat()}:{threshold}"),
                shift=first, section="invite")
        except Exception:
            logger.exception("auto shortfall alert failed")
    return sent


def run_daily_auto_scheduling(today=None, dry_run=False):
    """One daily cron pass, shelter-driven (Phase 2).

    1. Auto-cancel past unfilled Signups at date+7 (grace week;
       recorded service is flagged, never cancelled).
    2. Expire day-3 invites (+ organizer notify).
    3. Send day-1/day-2 reminders.
    4. For every future Signup with host or delivery open in a
       program whose kill switch is on, top pending invites up
       to 3 (Any / Host-intent / Delivery-intent) from auto-ON
       inactive-first families passing the anti-nagging guards,
       never re-inviting a family to a Signup it
       declined/skipped/expired on.
    5. Signups within 21 days still below 3 pending with the
       pool exhausted feed one organizer shortfall alert per
       shelter cluster + date at T-21/T-7/T-2 (deduped).
    Returns a counts/reasons report (no names/phones, safe to log).
    """
    today = today or timezone.localdate()
    report = {"expired": 0, "reminded": 0, "scanned": 0,
              "offered": 0, "skipped": {}, "dry_run": dry_run,
              "auto_cancelled": 0, "auto_cancel_flagged": 0,
              "auto_completed": 0,
              "shortfalls": 0, "shortfall_alerts": 0}

    def skip(reason, count=1):
        report["skipped"][reason] = \
            report["skipped"].get(reason, 0) + count

    done = auto_complete_past_signups(today=today, dry_run=dry_run)
    report["auto_completed"] = len(done["completed"])
    auto = auto_cancel_past_unfilled(today=today, dry_run=dry_run)
    report["auto_cancelled"] = len(auto["cancelled"])
    report["auto_cancel_flagged"] = len(auto["flagged"])
    if not dry_run:
        report["expired"] = expire_stale_offers(today=today)
        report["reminded"] = remind_waiting_offers(today=today)
        # Invite to future Signups that exist; Signup generation
        # stays with the organizer generate action / shelter setup.

    signups = (Shift.objects.filter(
        primary_shift__isnull=True, date__gte=today,
        status__in=[Shift.Status.OPEN, Shift.Status.OFFERED,
                    Shift.Status.ASSIGNED],
        shelter__is_active=True,
        shelter__program__auto_scheduling_enabled=True,
        shelter__program__is_active=True)
        .select_related("shelter", "shelter__program")
        .order_by("date", "shelter__name"))
    shortfalls = []
    for shift in signups:
        intent = auto_invite_intent(shift)[0]
        if intent is None:
            continue
        if pending_invite_count(shift) >= AUTO_PENDING_TARGET:
            continue
        report["scanned"] += 1
        created, skipped = top_up_auto_invites(
            shift, today=today, dry_run=dry_run)
        report["offered"] += len(created)
        for reason, count in skipped.items():
            skip(reason, count)
        if dry_run and skipped.get("would_offer"):
            report["offered"] += 0  # would_offer counted in skipped
        # Shortfall: still below target after top-up and inside
        # the first alert threshold. Pool-exhausted is verified
        # when the cluster alert computes reason counts
        # (eligible_left must be 0).
        pending = pending_invite_count(shift)
        if dry_run:
            pending += skipped.get("would_offer", 0)
        if pending < AUTO_PENDING_TARGET and \
                _shortfall_threshold((shift.date - today).days) \
                is not None:
            shortfalls.append({
                "shift": shift, "intent": intent,
                "pending": pending,
                "invited_ids": {o.family_id for o in created}})
    report["shortfalls"] = len(shortfalls)
    if shortfalls and not dry_run:
        report["shortfall_alerts"] = _send_cluster_shortfall_alerts(
            shortfalls, today)
    return report
