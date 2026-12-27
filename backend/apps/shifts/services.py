"""Fair scheduling, shift generation, offers/alternates, reminders.

Fairness idea (family-as-unit, target 2-3 services/year): prefer families
who have served least in the rolling last 12 months, whose last service was
longest ago, who prefer this shelter, and who are
not in a post-decline cooldown. The score is explainable: every component
is returned so a coordinator can see *why* a family ranks where it does.
"""
import logging
import math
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
from apps.families.models import Family

from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    ReplacementRequest,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
)

logger = logging.getLogger(__name__)

DECLINE_COOLDOWN_DAYS = 30
TARGET_MIN, TARGET_MAX = 2, 3
# A family is eligible for an auto-scheduling offer for a Signup on
# or after one week after its last successful cooking party.
AUTO_SCHEDULING_ELIGIBILITY_DAYS = 7


def auto_scheduling_config(program, family=None):
    """Resolved auto-scheduling settings: family override (on the
    WhatsAppOptIn record) wins over the organizer's program
    defaults. Defaults preserve the original behaviour: gap 7 days,
    no quarterly cap, 3-day confirmation wait, daily reminder."""
    config = {
        "program_enabled": True,
        "gap_days": AUTO_SCHEDULING_ELIGIBILITY_DAYS,
        "max_cooks_per_quarter": 0,
        "confirmation_wait_days": 3,
        "reminder_cadence_days": 1,
    }
    if program is not None:
        config.update(
            program_enabled=bool(program.auto_scheduling_enabled),
            gap_days=program.auto_gap_days,
            max_cooks_per_quarter=program.auto_max_cooks_per_quarter,
            confirmation_wait_days=program.auto_confirmation_wait_days,
            reminder_cadence_days=program.auto_reminder_cadence_days)
    if program is not None and family is not None:
        from apps.communications.optin import get_opt_in
        record = get_opt_in(program, family)
        if record is not None:
            for key, field in (
                    ("gap_days", "auto_gap_days"),
                    ("max_cooks_per_quarter",
                     "auto_max_cooks_per_quarter"),
                    ("confirmation_wait_days",
                     "auto_confirmation_wait_days"),
                    ("reminder_cadence_days",
                     "auto_reminder_cadence_days")):
                value = getattr(record, field)
                if value is not None:
                    config[key] = value
    return config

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
    service does not start the one-week wait. Future-dated records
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
    if last_cooking_party_date is None:
        return None
    return last_cooking_party_date + timedelta(
        days=AUTO_SCHEDULING_ELIGIBILITY_DAYS if gap_days is None
        else gap_days)


def auto_scheduling_eligibility(program, family, today=None,
                                last_date=_UNSET):
    """Eligibility fields (ISO dates) for organizer/volunteer APIs.

    ``auto_scheduling_eligible_from`` is the earliest Signup date an
    auto-scheduling offer may be for: last successful cooking party
    + 7 days, or null when the family has not cooked yet (no wait).
    ``is_eligible`` says whether that date has arrived as of today.
    """
    today = today or timezone.localdate()
    if last_date is _UNSET:
        last_date = last_successful_cooking_party_date(
            program, family, today=today)
    gap = auto_scheduling_config(program, family)["gap_days"]
    eligible_from = auto_scheduling_eligible_from_date(last_date, gap)
    last_iso = last_date.isoformat() if last_date else None
    eligible_iso = eligible_from.isoformat() if eligible_from else None
    is_eligible = eligible_from is None or today >= eligible_from
    return {
        "last_successful_cooking_party_date": last_iso,
        "last_cooking_party_date": last_iso,
        "last_successful_service_date": last_iso,
        "auto_scheduling_eligible_from": eligible_iso,
        "eligible_from": eligible_iso,
        "eligibility_date": eligible_iso,
        "is_eligible": is_eligible,
        "auto_scheduling_is_eligible": is_eligible,
    }


def main_shelter_for_family(program, family):
    """The organizer-set main shelter for auto-scheduling.

    Stored compatibly in the existing fields: the family's
    preferred shelter (when it is in this program), else its active
    preferred shelter mapping in this program (legacy rows)."""
    if family is None:
        return None
    preferred_id = getattr(family, "preferred_shelter_id", None)
    if preferred_id:
        preferred = family.preferred_shelter
        if program is None or preferred.program_id == program.id:
            return preferred
    if program is None:
        return None
    from apps.shelters.models import ShelterVolunteer

    mapping = (ShelterVolunteer.objects.filter(
        family=family, shelter__program=program, is_active=True,
        preferred=True).select_related("shelter")
        .order_by("-updated_at").first())
    return mapping.shelter if mapping else None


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
                            offered_offer=_UNSET, main_shelter=_UNSET):
    """One auto-scheduling shape for organizer and volunteer APIs:
    mode, main shelter, currently offered Signup, pending family
    request, and the one-week eligibility date. The family or an
    organizer changes the mode; only an organizer sets the main
    shelter."""
    today = today or timezone.localdate()
    if main_shelter is _UNSET:
        main_shelter = main_shelter_for_family(program, family)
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
        "main_shelter_id": str(main_shelter.id) if main_shelter else None,
        "main_shelter_name": main_shelter.name if main_shelter else None,
        "main_shelter": ({"id": str(main_shelter.id),
                          "name": main_shelter.name,
                          "slug": main_shelter.slug}
                         if main_shelter else None),
        "offered_sunday": offered,
        "next_offered_sunday": offered,
    }
    payload.update(auto_scheduling_eligibility(
        program, family, today=today, last_date=last_date))
    config = auto_scheduling_config(program, family)
    payload["config"] = config
    payload["program_auto_scheduling_enabled"] = config["program_enabled"]
    overrides = {}
    if program is not None and family is not None:
        from apps.communications.optin import get_opt_in
        record = get_opt_in(program, family)
        if record is not None:
            overrides = {
                "gap_days": record.auto_gap_days,
                "max_cooks_per_quarter":
                    record.auto_max_cooks_per_quarter,
                "confirmation_wait_days":
                    record.auto_confirmation_wait_days,
                "reminder_cadence_days":
                    record.auto_reminder_cadence_days,
            }
    payload["config_overrides"] = overrides
    if program is not None:
        payload["program_config"] = {
            "gap_days": program.auto_gap_days,
            "max_cooks_per_quarter": program.auto_max_cooks_per_quarter,
            "confirmation_wait_days":
                program.auto_confirmation_wait_days,
            "reminder_cadence_days": program.auto_reminder_cadence_days,
        }
    return payload


def _family_stats(family_ids, today):
    since = today - timedelta(days=365)
    rows = (ServiceRecord.objects.filter(family_id__in=family_ids, verified=True)
            .values("family_id")
            .annotate(last_served=Max("service_date"),
                      services_12m=Count("id", filter=Q(service_date__gte=since))))
    return {r["family_id"]: r for r in rows}


def rank_families(shelter=None, today=None, families=None):
    """Return [{family, score, reasons, services_last_12m, last_served}] best-first."""
    today = today or timezone.localdate()
    qs = families if families is not None else Family.objects.filter(is_active=True)
    if shelter is not None and families is None:
        # Volunteer is an explicit per-program membership, not inherent
        # to having a login/family: only active member families of this
        # shelter's program are ever ranked/offered its shifts. A
        # supervisor/coordinator who is not a volunteer here (even with
        # a family profile) never appears.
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
        # Mapped ineligible for this shelter: never offered its shifts.
        families = [f for f in families
                    if not (f.id in mappings and not mappings[f.id].eligible)]
    stats = _family_stats([f.id for f in families], today)
    last_cooking = (last_successful_cooking_party_dates(
        shelter.program, [f.id for f in families], today=today)
        if shelter is not None else {})
    cooldown_since = timezone.now() - timedelta(days=DECLINE_COOLDOWN_DAYS)
    recent_declines = set(ShiftOffer.objects.filter(
        family_id__in=[f.id for f in families], status=ShiftOffer.Status.DECLINED,
        responded_at__gte=cooldown_since).values_list("family_id", flat=True))
    upcoming = set(ShiftOffer.objects.filter(
        family_id__in=[f.id for f in families], status=ShiftOffer.Status.ACCEPTED,
        shift__date__gte=today).exclude(
        shift__status__in=[Shift.Status.CANCELLED,
                           Shift.Status.COMPLETED]).values_list("family_id", flat=True))

    ranked = []
    for fam in families:
        s = stats.get(fam.id, {})
        services = s.get("services_12m") or 0
        last = s.get("last_served")
        days_since = (today - last).days if last else 999
        score, reasons = 0.0, []
        # Least-served first; below target gets a boost, above target a penalty.
        score += (TARGET_MAX - services) * 40
        reasons.append(f"{services} service(s) in last 12 months (target {TARGET_MIN}-{TARGET_MAX}/yr)")
        score += min(days_since, 365) / 10.0
        reasons.append("never served" if not last else f"last served {days_since} day(s) ago")
        if shelter is not None:
            mapping = mappings.get(fam.id)
            if mapping is not None:
                # Coordinator/volunteer shelter mapping outranks the
                # generic fairness signals; preferred maps rank first.
                score += 60
                reasons.append(f"mapped volunteer for {shelter.name}")
                if mapping.preferred:
                    score += 40
                    reasons.append(f"preferred volunteer for {shelter.name}")
            if fam.preferred_shelter_id == shelter.id:
                score += 25
                reasons.append(f"prefers {shelter.name}")
        if fam.id in recent_declines:
            score -= 50
            reasons.append(f"declined within {DECLINE_COOLDOWN_DAYS} days (cooldown)")
        if fam.id in upcoming:
            score -= 60
            reasons.append("already has an upcoming accepted shift")
        manual_only = False
        if shelter is not None:
            from apps.communications.optin import is_manual_only

            manual_only = is_manual_only(shelter.program, fam)
            if manual_only:
                reasons.append(
                    "auto-scheduling off (not enabled by an "
                    "organizer, or opted out): never auto-offered, "
                    "can manually pick shifts")
        mapping = mappings.get(fam.id) if shelter is not None else None
        last_party = last_cooking.get(fam.id)
        eligible_from = auto_scheduling_eligible_from_date(last_party)
        if eligible_from is not None and eligible_from > today:
            reasons.append(
                "auto-scheduling eligible from "
                f"{eligible_from.isoformat()} (one week after the "
                "last successful cooking party)")
        ranked.append({"family": fam, "score": round(score, 2), "reasons": reasons,
                       "services_last_12m": services, "last_served": last,
                       "manual_only": manual_only,
                       "last_successful_cooking_party_date": last_party,
                       "auto_scheduling_eligible_from": eligible_from,
                       "mapped_here": bool(mapping and mapping.eligible),
                       "preferred_here": bool(mapping and mapping.preferred)})
    return sorted(ranked, key=lambda r: (-r["score"], r["family"].name))


def next_sundays(start, count):
    """The next `count` Signups on/after start (start itself if it is Signup)."""
    offset = (6 - start.weekday()) % 7  # Monday=0 ... Sunday=6
    first = start + timedelta(days=offset)
    return [first + timedelta(weeks=i) for i in range(count)]


def generate_shifts(shelter, weeks=12, start=None):
    """Create missing signups for a shelter. Idempotent."""
    start = start or timezone.localdate()
    created = []
    for sunday in next_sundays(start, weeks):
        shift, was_created = Shift.objects.get_or_create(
            shelter=shelter, date=sunday,
            defaults={"meals_needed": shelter.meals_needed})
        if was_created:
            created.append(shift)
    return created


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
    """Offer an open shift, preferring this shelter's mapped
    families, and report who was offered / who was skipped and why.

    Order: mapped-here families first (then fairness score), then
    everyone else. Blocked families and families who cannot receive
    a WhatsApp offer are skipped, never silently offered an
    unreachable signup.
    """
    from apps.communications.optin import can_send_business_message
    from apps.core.utils import display_name

    ranked = [r for r in rank_families(shelter=shift.shelter)
              if r["family"].id not in exclude_family_ids]
    ranked.sort(key=lambda r: (
        0 if r.get("mapped_here") else 1,
        -r["score"], r["family"].name))
    report = {
        "shelter_name": shift.shelter.name,
        "date": shift.date.isoformat(),
        "offered": None,
        "skipped": [],
        "skipped_counts": {},
    }

    def skip(cand, reason, label):
        report["skipped_counts"][reason] = \
            report["skipped_counts"].get(reason, 0) + 1
        # Name the regulars the organizer expects to hear about;
        # count the rest so the notice stays readable at 400 families.
        if cand.get("mapped_here"):
            report["skipped"].append({
                "family_name": display_name(cand["family"].name),
                "reason": reason, "reason_label": label,
                "mapped_here": bool(cand.get("mapped_here")),
            })

    from apps.programs.access import family_blocked

    for cand in ranked:
        fam = cand["family"]
        if family_blocked(shift.shelter.program, fam):
            skip(cand, "number_blocked", "number is blocked from signups")
            continue
        if cand.get("manual_only"):
            skip(cand, "manual_only",
                 "auto-scheduling off or no main shelter set yet")
            continue
        eligible_from = cand.get("auto_scheduling_eligible_from")
        if eligible_from is not None and shift.date < eligible_from:
            # No auto-scheduling offer for a Signup before one week
            # after the family's last successful cooking party.
            skip(cand, "recent_cooking_party",
                 "cooked recently; auto-scheduling eligible from "
                 f"{eligible_from.isoformat()}")
            continue
        allowed, reason, _record = can_send_business_message(
            shift.shelter.program, fam)
        if not allowed:
            skip(cand, reason, {
                "opt_in_unknown": "auto-scheduling not turned on for them yet",
                "opted_out": "turned off WhatsApp messages",
                "opt_in_confirmation_required":
                    "auto-scheduling not turned on for them yet",
            }.get(reason, reason))
            continue
        if ShiftOffer.objects.filter(shift=shift, family=fam,
                                     status__in=["offered", "accepted"]).exists():
            skip(cand, "already_offered", "already offered this Signup")
            continue
        if has_terminal_invite(fam, shift):
            skip(cand, "terminal_invite",
                 "already declined or let an invite lapse for this Signup")
            continue
        offer = ShiftOffer.objects.create(
            shift=shift, family=fam, source=ShiftOffer.Source.AUTO,
            expires_at=invite_expires_at(shift))
        shift.status = Shift.Status.OFFERED
        shift.save(update_fields=["status", "updated_at"])
        _notify_family(fam, settings.WHATSAPP_OFFER_TEMPLATE,
                       f"Namaste {fam.name}! Would your family like to cook + deliver "
                       f"for {shift.shelter.name} on Sunday {shift.date:%b %d}? "
                       f"Reply YES to accept or NO and we will suggest 3 other Signups.",
                       reference_id=offer.id, program=shift.shelter.program,
                       template_kind="offer", shift=shift)
        report["offered"] = {
            "family_name": display_name(fam.name),
            "mapped_here": bool(cand.get("mapped_here")),
        }
        return offer, report
    return None, report


def cooks_this_quarter(program, family, today=None):
    """Successful + already-accepted cooks in today's calendar
    quarter, for the max-cooks-per-quarter cap."""
    today = today or timezone.localdate()
    quarter_start = today.replace(
        month=((today.month - 1) // 3) * 3 + 1, day=1)
    quarter_end = (quarter_start.replace(year=quarter_start.year + 1)
                   if quarter_start.month == 10 else
                   quarter_start.replace(month=quarter_start.month + 3))
    dates = set()
    for when in ServiceRecord.objects.filter(
            family=family, verified=True,
            service_date__gte=quarter_start,
            service_date__lt=quarter_end,
            kind__in=[ServiceRecord.Kind.COOK_DELIVERY,
                      ServiceRecord.Kind.COOKING_PARTY_HOST,
                      ServiceRecord.Kind.COOKING_PARTY_JOIN,
                      ServiceRecord.Kind.IMPORTED],
            ).values_list("service_date", flat=True):
        dates.add(when)
    for when in ShiftOffer.objects.filter(
            family=family,
            status__in=[ShiftOffer.Status.ACCEPTED,
                        ShiftOffer.Status.COMPLETED],
            role__in=[ShiftOffer.Role.COOK,
                      ShiftOffer.Role.COOK_DELIVERY],
            shift__shelter__program=program,
            shift__date__gte=quarter_start,
            shift__date__lt=quarter_end,
            ).values_list("shift__date", flat=True):
        dates.add(when)
    return len(dates)


@transaction.atomic
def offer_next_open_sunday_to_family(program, family, main_shelter,
                                     actor=None, today=None):
    """Offer this family the next open Signup at its main shelter.

    Used when an organizer switches a family to auto-scheduling:
    the earliest future Signup at the main shelter that still needs
    a family, is not before the family's one-week eligibility date
    (last successful cooking party + 7 days), and does not clash
    with a Signup the family already holds or declined. WhatsApp
    opt-in policy is checked first: unknown/opted-out families,
    and families an organizer has not enabled auto-scheduling
    for, are never offered an unreachable Signup. Accepting the
    offer groups nearby unassigned shelters that Signup through the
    existing accept path (accept_offer -> assign_family).

    Returns {offer, created, reason, eligibility...}; ``offer`` is
    the live pending offer when one exists or was created.
    """
    from apps.communications.optin import (
        adult_contact,
        can_send_business_message,
        is_manual_only,
    )
    from apps.programs.models import ProgramMembership

    today = today or timezone.localdate()
    eligibility = auto_scheduling_eligibility(program, family, today=today)
    result = {"offer": None, "created": False, "reason": "",
              **eligibility}

    def done(reason, offer=None, created=False):
        result.update(reason=reason, offer=offer, created=created)
        return result

    from apps.programs.access import family_blocked

    if family_blocked(program, family):
        return done("number_blocked")
    if not ProgramMembership.objects.filter(
            program=program, family=family,
            status=ProgramMembership.Status.ACTIVE).exists():
        return done("membership_not_active")
    if is_manual_only(program, family):
        return done("manual_only")
    member, minor_only = adult_contact(family)
    if member is None:
        return done("minor_no_adult_contact" if minor_only
                    else "no_adult_contact")
    allowed, reason, _record = can_send_business_message(
        program, family, phone=member.phone)
    if not allowed:
        # Organizer UI wording for the unknown-opt-in case.
        return done("unknown" if reason == "opt_in_unknown" else reason)

    existing = (ShiftOffer.objects.filter(
        family=family, shift__shelter=main_shelter,
        shift__date__gte=today,
        status__in=[ShiftOffer.Status.OFFERED,
                    ShiftOffer.Status.ACCEPTED])
        .select_related("shift", "shift__shelter")
        .order_by("shift__date").first())
    if existing is not None:
        if existing.status == ShiftOffer.Status.OFFERED:
            return done("already_offered", offer=existing)
        return done("already_accepted")

    config = auto_scheduling_config(program, family)
    if not config["program_enabled"]:
        return done("program_auto_scheduling_off")
    if cooks_this_quarter(program, family, today) >= \
            config["max_cooks_per_quarter"] > 0:
        return done("max_cooks_per_quarter")
    eligible_from = auto_scheduling_eligible_from_date(
        last_successful_cooking_party_date(program, family, today=today),
        config["gap_days"])
    earliest = max(today, eligible_from) if eligible_from else today
    # Dates the family already holds (any shelter) or declined at
    # the main shelter are never re-offered.
    held_dates = set(ShiftOffer.objects.filter(
        family=family, shift__date__gte=today,
        status__in=[ShiftOffer.Status.OFFERED,
                    ShiftOffer.Status.ACCEPTED],
    ).values_list("shift__date", flat=True))
    declined_shift_ids = set(ShiftOffer.objects.filter(
        family=family, shift__shelter=main_shelter,
        status__in=[ShiftOffer.Status.DECLINED,
                    ShiftOffer.Status.EXPIRED],
    ).values_list("shift_id", flat=True))

    candidates = (Shift.objects.select_for_update(of=("self",))
                  .select_related("shelter", "shelter__program")
                  .filter(shelter=main_shelter,
                          status=Shift.Status.OPEN,
                          primary_shift__isnull=True,
                          date__gte=earliest, date__week_day=1)
                  .exclude(pk__in=declined_shift_ids)
                  .exclude(offers__status__in=[
                      ShiftOffer.Status.ACCEPTED,
                      ShiftOffer.Status.COMPLETED])
                  .order_by("date"))
    shift = None
    seen = set()
    for candidate in candidates:
        if candidate.pk in seen or candidate.date in held_dates:
            continue
        seen.add(candidate.pk)
        shift = candidate
        break
    if shift is None:
        # Say plainly when Signups exist but all sit inside the
        # one-week wait, so the organizer is not left guessing.
        if eligible_from is not None and eligible_from > today and \
                Shift.objects.filter(
                    shelter=main_shelter, status=Shift.Status.OPEN,
                    primary_shift__isnull=True, date__gte=today,
                    date__lt=eligible_from, date__week_day=1).exists():
            return done(
                "no_open_sunday_on_or_after_eligibility_date")
        return done("no_open_sunday")

    offer = ShiftOffer.objects.create(
        shift=shift, family=family,
        role=ShiftOffer.Role.COOK_DELIVERY,
        source=ShiftOffer.Source.AUTO, invited_by=actor,
        expires_at=invite_expires_at(shift))
    shift.status = Shift.Status.OFFERED
    shift.save(update_fields=["status", "updated_at"])
    _notify_family(
        family, settings.WHATSAPP_OFFER_TEMPLATE,
        f"Namaste {family.name}! Would your family like to cook + "
        f"deliver for {main_shelter.name} on Sunday "
        f"{shift.date:%b %d}? Nearby shelters that still need a "
        f"family that Signup will be grouped with it when you "
        f"accept, so you cook for them in one go. Reply YES to "
        f"accept or NO and we will suggest 3 other Signups.",
        reference_id=offer.id, program=program,
        template_kind="offer", shift=shift)
    return done("offered", offer=offer, created=True)


def alternate_shifts(offer, limit=3):
    """Three other open Signups to offer after a decline (same shelter first)."""
    # Alternates stay inside the same program.
    base = Shift.objects.filter(status=Shift.Status.OPEN, date__gt=timezone.localdate(),
                                primary_shift__isnull=True,
                                shelter__program=offer.shift.shelter.program) \
        .exclude(pk=offer.shift_id).select_related("shelter").order_by("date")
    terminal_ids = [s.pk for s in base if has_terminal_invite(offer.family, s)]
    base = base.exclude(pk__in=terminal_ids)
    same = list(base.filter(shelter=offer.shift.shelter)[:limit])
    if len(same) < limit:
        same += list(base.exclude(shelter=offer.shift.shelter)[:limit - len(same)])
    return same[:limit]


def accept_offer(offer, group_nearby=True, role=None):
    """Family accepts an invite and picks a role: host (cook),
    host+delivery, contributor, or delivery. First host wins;
    other invitees may still accept contributor/delivery.
    Nearby shelters club on first team join (group_nearby=False
    opts out)."""
    chosen = role or offer.role
    if chosen not in ShiftOffer.Role.values:
        raise ValueError(f"role must be one of {ShiftOffer.Role.values}")
    primary = primary_of(offer.shift)
    if not slot_open(primary, chosen):
        raise ValueError(
            "That role is already filled. Contributor or another "
            "date may still be open.")
    if chosen != offer.role:
        offer.role = chosen
        offer.save(update_fields=["role", "updated_at"])
    assign_family(offer.shift, offer.family, chosen, notify=False,
                  group_nearby=group_nearby)
    offer.refresh_from_db()
    shift = offer.shift
    _notify_family(offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                   f"Thank you! Your family is confirmed for {shift.shelter.name} "
                   f"on Sunday {shift.date:%b %d}."
                   + group_summary_text(shift)
                   + " Reminders will follow.",
                   reference_id=offer.id, program=shift.shelter.program,
                   template_kind="confirmed", shift=shift)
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


@transaction.atomic
def complete_delivery(run, meals=None):
    """Mark the primary delivery delivered; record verified service.

    Grouped: one run on the primary, stage propagates to linked,
    offers complete on every grouped shift, and a service record
    lands per shelter with that shelter's own meals (per-shelter
    meals preserved; a solo Signup uses meals_delivered)."""
    primary = primary_of(run.shift)
    if run.shift_id != primary.pk:
        existing = DeliveryRun.objects.filter(shift=primary).first()
        if existing is not None and existing.pk != run.pk:
            run = existing
        else:
            run.shift = primary
    run.status = DeliveryRun.Status.DELIVERED
    run.delivered_at = timezone.now()
    if meals is not None:
        run.meals_delivered = meals
    run.save()
    grouped = grouped_shifts(primary)
    # Lifecycle: delivered Signup waits for host pics/details, then
    # organizer post, only then Completed.
    primary.status = Shift.Status.WAITING_FOR_PICS
    primary.save(update_fields=["status", "updated_at"])
    _propagate_status(primary)
    # Cook and delivery may be different families; both served.
    served = {run.family_id: run.family}
    cook = slot_family(primary, "cook")
    if cook is not None:
        served[cook.id] = cook
    ShiftOffer.objects.filter(
        shift__in=grouped, status=ShiftOffer.Status.ACCEPTED).update(
        status=ShiftOffer.Status.COMPLETED)
    for grouped_shift in grouped:
        meals_served = (grouped_shift.meals_needed if len(grouped) > 1
                        else run.meals_delivered
                        or grouped_shift.meals_needed)
        for family in served.values():
            record_service_credit(
                family, grouped_shift.shelter, grouped_shift.date,
                ServiceRecord.Kind.COOK_DELIVERY, meals_served,
                shift=grouped_shift)
    return run


def send_due_reminders(today=None):
    """1-month and 1-week reminders for accepted offers. Returns count sent.

    Run daily from cron / a management command in production.
    """
    today = today or timezone.localdate()
    sent = 0
    offers = ShiftOffer.objects.filter(
        status=ShiftOffer.Status.ACCEPTED, shift__date__gte=today,
        shift__primary_shift__isnull=True).select_related(
        "shift", "shift__shelter", "family")
    for offer in offers:
        days = (offer.shift.date - today).days
        if days <= 30 and offer.reminder_1month_sent_at is None:
            log = _notify_family(offer.family, settings.WHATSAPP_REMINDER_1MONTH_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"on Sunday {offer.shift.date:%b %d} (about a month away). "
                           f"Menu: {', '.join(m.name for m in offer.shift.menu_items.all()) or 'to be chosen'}."
                           + group_summary_text(offer.shift) + " "
                           "Need a substitute? Reply and we will help.",
                           reference_id=offer.id,
                           program=offer.shift.shelter.program,
                           template_kind="reminder_1month",
                           shift=offer.shift)
            # Policy-blocked (opted out / unknown opt-in): not sent,
            # not marked — a later re-opt-in still gets the reminder.
            if log is not None and log.status != "blocked":
                offer.reminder_1month_sent_at = timezone.now()
                offer.save(update_fields=["reminder_1month_sent_at", "updated_at"])
                sent += 1
        if days <= 7 and offer.reminder_1week_sent_at is None:
            log = _notify_family(offer.family, settings.WHATSAPP_REMINDER_1WEEK_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"this Signup {offer.shift.date:%b %d}. "
                           f"Menu: {', '.join(m.name for m in offer.shift.menu_items.all()) or 'to be chosen'}."
                           + group_summary_text(offer.shift) + " "
                           "Need a substitute? Reply and we will help.",
                           reference_id=offer.id,
                           program=offer.shift.shelter.program,
                           template_kind="reminder_1week",
                           shift=offer.shift)
            if log is not None and log.status != "blocked":
                offer.reminder_1week_sent_at = timezone.now()
                offer.save(update_fields=["reminder_1week_sent_at", "updated_at"])
                sent += 1
    return sent


def request_replacement(offer, note=""):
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
            f"Coverage is needed for {req.shift.shelter.name} on "
            f"Signup {req.shift.date:%b %d}. Reply YES if your family "
            f"can cover, or NO if not available.",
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
                   reference_type="shift_offer"):
    """Business-initiated shift message, policy-checked.

    Opt-in enforcement (communications/optin.py): opted-out always
    blocked; unknown blocked; attested blocked under a program's
    confirmation_required strictness. Blocked attempts are logged
    (status=blocked) for supervisor visibility and nothing is sent.
    The first message to a non-user volunteer is preceded once by an
    introduction (program name, why, STOP). Minors never receive
    WhatsApp directly — routed to the adult primary contact.
    Returns the NotificationLog (sent or blocked) or None.
    """
    from apps.communications.optin import (
        adult_contact,
        can_send_business_message,
        is_manual_only,
        welcome_body,
    )

    if program is None:
        if shift is not None:
            program = shift.shelter.program
        elif party is not None:
            program = party.program
        else:
            membership = family.program_memberships.filter(
                status="active").select_related("program").first()
            program = membership.program if membership else None
    member, minor_only = adult_contact(family)
    if member is None:
        if minor_only is not None:
            return _blocked_log(family, template, body, minor_only.phone,
                                "minor_no_adult_contact", reference_id,
                                program, reference_type=reference_type)
        return None
    # Auto-scheduling opt-out (manual-only): no offer messages, but
    # confirmations/reminders for shifts they chose still go out.
    if template_kind == "offer" and is_manual_only(program, family):
        return _blocked_log(family, template, body, member.phone,
                            "auto_scheduling_opt_out", reference_id,
                            program, reference_type=reference_type)
    allowed, reason, record = can_send_business_message(
        program, family, phone=member.phone)
    if not allowed:
        return _blocked_log(family, template, body, member.phone, reason,
                            reference_id, program,
                            reference_type=reference_type)
    # First business message to a non-user volunteer: introduction
    # first (once, tracked on the opt-in record).
    if record is not None and record.intro_sent_at is None and \
            not family.members.filter(user__isnull=False).exists():
        intro = send_whatsapp(
            member.phone, settings.WHATSAPP_INTRO_TEMPLATE,
            body=welcome_body(program),
            payload={"template_params": [first_name(member.name)],
                     "button_payloads": [
                         button_payload("intro", a, family.id)
                         for a in ("yes", "manual", "leave")]},
            user=member.user, reference_type="program_intro",
            reference_id=record.id, program=program, template_kind="intro")
        if intro.status in ("sent", "dev"):
            record.intro_sent_at = timezone.now()
            record.save(update_fields=["intro_sent_at", "updated_at"])
    # Phone-only volunteers (no login account) get a secure action
    # link in the WhatsApp message: invite card, photo upload, and
    # join-request approval without the app. Generated at send time;
    # the console provider logs it in dev like any message body.
    if shift is not None:
        shift = primary_of(shift)
    if shift is not None or party is not None:
        from .action_links import create_action_link, family_has_login

        if not family_has_login(family):
            if party is None and shift is not None:
                party = primary_of(shift).parties.order_by(
                    "created_at").first()
                if party is not None and party.host_family_id != family.id:
                    party = None
            _, _, url = create_action_link(
                family, party=party, shift=shift, program=program)
            body = (f"{body}\n\nNo app needed — your secure link to "
                    f"view the invite card, upload pictures, and "
                    f"approve join requests: {url}")
    # Sends from the shift program's own WhatsApp account when
    # configured; env account is the fallback (resolution.py).
    payload = {}
    if template_kind in ("offer", "confirmed", "reminder_1month",
                         "reminder_1week", "replacement",
                         "service_completed") and shift is not None:
        places = ", ".join(g.shelter.name for g in grouped_shifts(shift))
        payload["template_params"] = [
            first_name(member.name), places,
            f"Sunday, {shift.date:%B %d}"]
    elif template_kind == "party_join" and party is not None:
        payload["template_params"] = [
            first_name(member.name),
            "your request was not accepted" if "not accepted" in body
            else "your request was accepted",
            f"Sunday, {party.date:%B %d}",
            party.shift.shelter.name if party.shift else "the cooking group"]
    actions = {
        "offer": ("accept", "decline"),
        "reminder_1month": ("confirm", "substitute"),
        "reminder_1week": ("confirm", "substitute"),
        "replacement": ("cover", "decline"),
    }.get(template_kind or "")
    if actions:
        payload["button_payloads"] = [
            button_payload(template_kind, a, reference_id)
            for a in actions]
    return send_whatsapp(member.phone, template, body=body, payload=payload,
                         user=member.user, reference_type=reference_type,
                         reference_id=reference_id, program=program,
                         template_kind=template_kind)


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


CONTRIBUTOR_CAP = 8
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


def slot_open(shift, role):
    """True if `role` can still be taken. Contributor is capped
    at 8 families; host/delivery are single slots."""
    if role == ShiftOffer.Role.CONTRIBUTOR:
        return contributor_count(shift) < CONTRIBUTOR_CAP
    return all(slot_family(shift, slot) is None
               for slot in SLOTS if role_covers(role, slot))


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
                  source=ShiftOffer.Source.AUTO, invited_by=None):
    """Create a pending invite, enforcing never-re-invite and one
    live invite per family + Signup. Returns None if blocked."""
    primary = primary_of(shift)
    if has_terminal_invite(family, primary):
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
    promoted.save()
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
        _clear_host_details(other)
        other.save()
        other.menu_items.clear()
    return linked


def _notify_organizers_unlinked(primary, unlinked, host, meals_removed,
                                previous_total, new_total, actor=None,
                                promoted=None):
    """Tell the program's organizers a removed shelter needs a family
    again: program supervisors + coordinators of the removed, primary
    and (when the primary itself was removed) promoted shelters,
    deduped, never the actor, suppressed numbers skipped. Best-effort
    (a failed send never undoes the removal); returns how many
    organizers were messaged."""
    from apps.communications.optin import is_suppressed
    from apps.programs.models import ProgramSupervisor
    from apps.shelters.models import CoordinatorAssignment

    program = primary.shelter.program
    recipients = {}
    for supervision in ProgramSupervisor.objects.filter(
            program=program, is_active=True).select_related("user"):
        recipients[supervision.user_id] = supervision.user
    shelter_ids = {unlinked.shelter_id, primary.shelter_id}
    if promoted is not None:
        shelter_ids.add(promoted.shelter_id)
    for assignment in CoordinatorAssignment.objects.filter(
            shelter_id__in=shelter_ids,
            is_active=True).select_related("user"):
        recipients[assignment.user_id] = assignment.user
    host_name = host.name if host else "The host family"
    if promoted is not None:
        body = (
            f"Update: {host_name} removed {unlinked.shelter.name} "
            f"({meals_removed} meals), the main shelter, from the "
            f"grouped Signup on {primary.date:%b %d}, so "
            f"{unlinked.shelter.name} now needs a family. "
            f"{promoted.shelter.name} is now the main shelter for "
            f"the remaining grouped Signup. The grouped total drops "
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
    notified = 0
    for user in recipients.values():
        if actor is not None and user.id == actor.id:
            continue
        if not user.phone or is_suppressed(user.phone, program):
            continue
        try:
            send_whatsapp(
                user.phone, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                body=body, user=user, reference_type="shift_unlinked",
                reference_id=unlinked.id, program=program,
                template_kind="confirmed")
            notified += 1
        except Exception:  # notification must never break the unlink
            continue
    return notified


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
                offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                f"Update: {shift.shelter.name} on {shift.date:%b %d} "
                f"was unlinked from the grouped Signup and now needs "
                f"a family, so your family is no longer assigned to "
                f"it. Thank you for being willing to serve.",
                reference_id=shift.id, program=primary.shelter.program,
                template_kind="confirmed", shift=shift,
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
            f"Removed as the main shelter from the grouped Signup "
            f"({meals_removed} meals removed; "
            f"{new_primary.shelter.name} is now the main shelter, "
            f"new total {new_total}).")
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
                f"meals), the main shelter, was removed from your "
                f"grouped Signup on {primary.date:%b %d}, so you now "
                f"cook {new_total} meals in total and "
                f"{new_primary.shelter.name} is now the main shelter. "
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
            host, settings.WHATSAPP_CONFIRMED_TEMPLATE, host_body,
            reference_id=new_primary.id,
            program=primary.shelter.program,
            template_kind="confirmed", shift=new_primary,
            reference_type="shift_unlinked")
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
    }


def group_summary_text(shift):
    """One-line group note for host messages ('' when solo)."""
    grouped = grouped_shifts(shift)
    if len(grouped) < 2:
        return ""
    names = ", ".join(g.shelter.name for g in grouped)
    return (f" Nearby shelters are grouped with this Signup ({names}): "
            f"cook {sum(g.meals_needed for g in grouped)} meals in one "
            f"go, one cooking party, delivery pickup from your place.")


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
                    offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                    f"Update: {candidate.shelter.name} on "
                    f"{candidate.date:%b %d} is now grouped with "
                    f"{primary.shelter.name}. Your invite is still "
                    "open; you can accept a role or skip.",
                    reference_id=offer.id,
                    program=primary.shelter.program,
                    template_kind="confirmed", shift=primary)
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
            family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
            "Nearby shelters grouped with your Signup:"
            + group_summary_text(primary),
            reference_id=primary.id, program=primary.shelter.program,
            template_kind="confirmed", shift=primary)
    return linked


DEFAULT_MENU_NAMES = ("Rajma Masala", "Jeera Rice", "Mixed Vegetable Sabzi")


def ensure_default_menu(primary):
    """When a cook is confirmed and no menu is chosen yet, assign a
    sensible default so the host starts from something real: the
    shelter's own selection first, else Rajma + Jeera Rice + Mixed
    Vegetable Sabzi from the shared library. Never overwrites a
    menu the host/organizer already chose; host can change it any
    time before the Signup."""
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
    one checkable line each, with persisted checkoff state."""
    import math

    grouped = grouped_shifts(primary)
    total_meals = sum(g.meals_needed for g in grouped)
    checks = primary.supply_checks or {}
    lines = []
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
        if contributor_count(shift) >= CONTRIBUTOR_CAP:
            raise ValueError("Contributor spots are full for this Signup.")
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
                offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                f"Update: your family is no longer assigned to cook/deliver "
                f"for {shift.shelter.name} on {shift.date:%b %d}. "
                f"Thank you for being willing to serve.",
                reference_id=offer.id, program=shift.shelter.program,
                template_kind="confirmed", shift=shift)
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



@transaction.atomic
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
    if role == ShiftOffer.Role.CONTRIBUTOR and current.is_linked:
        current = primary_of(current)
    if role == ShiftOffer.Role.DELIVERY and is_grouped(current):
        primary = primary_of(current)
        offer = None
        for grouped in grouped_shifts(primary):
            offer = _assign_family(grouped, family, role, actor=actor,
                                   notify=notify and grouped.pk == primary.pk)
        _sync_delivery_run(primary)
        _refresh_group(primary)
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
    if group_nearby and (first_team_join
                         or role == ShiftOffer.Role.COOK_DELIVERY):
        group_nearby_shifts(current, family, actor=actor, notify=notify)
    return offer


@transaction.atomic
def confirm_self_signup(shift, family, role, actor=None, message=""):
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
        raise ValueError("That slot is already filled. Watch the "
                         "replacement list for openings.")
    assign_family(locked, family, role, actor=actor,
                  source=ShiftOffer.Source.MANUAL)
    application, _created = ShiftApplication.objects.update_or_create(
        shift=locked, family=family, role=role,
        status=ShiftApplication.Status.PENDING,
        defaults={"message": message or ""})
    application.status = ShiftApplication.Status.APPROVED
    application.reviewed_at = timezone.now()
    application.save(update_fields=["status", "reviewed_at", "updated_at"])
    # Other pending asks for a now-filled slot close out, told why.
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
                f"Thank you for applying for {locked.shelter.name} "
                f"on {locked.date:%b %d}; that slot is now filled.",
                program=locked.shelter.program, reference_id=other.id)
    _alert_organizers_signup(locked, family, role)
    return application


def _alert_organizers_signup(shift, family, role):
    """App-inbox alert to program supervisors + shelter
    coordinators when a family instant-confirms (issue #87).
    Inbox only: no WhatsApp to organizers. Never raises."""
    try:
        from apps.communications.app_notifications import send_push
        from apps.communications.models import AppNotification
        from apps.programs.models import ProgramSupervisor
        from apps.shelters.models import CoordinatorAssignment

        users = {}
        for row in ProgramSupervisor.objects.filter(
                program=shift.shelter.program, is_active=True
        ).select_related("user"):
            users[row.user_id] = row.user
        for row in CoordinatorAssignment.objects.filter(
                shelter=shift.shelter).select_related("user"):
            users[row.user_id] = row.user
        body = (f"{family.name} signed up ({role.replace('_', ' + ')}) "
                f"for {shift.shelter.name} on {shift.date:%b %d}. "
                f"Confirmed automatically; unassign in the app if "
                f"this needs to change.")
        for user in users.values():
            notification = AppNotification.objects.create(
                recipient_user=user,
                recipient_phone=getattr(user, "phone", "") or "",
                program=shift.shelter.program,
                kind="signup_confirmed",
                title="New Signup confirmed",
                body=body,
                deep_link={"route": "signups",
                           "params": {"filter": "mine"}},
                reference_type="shift",
                reference_id=str(shift.id))
            send_push(notification)
    except Exception:  # alert must never break the signup
        logger.exception("organizer signup alert failed")



@transaction.atomic
def unassign_slot(shift, role, actor=None, notify=True, _in_group=False):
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
        return affected
    if role_covers(role, "cook") and is_grouped(shift):
        detach_shift(shift)
        shift.refresh_from_db()
    affected = []
    for offer in accepted_offers(shift):
        if offer.status == ShiftOffer.Status.COMPLETED:
            continue
        if not any(role_covers(offer.role, slot) and role_covers(role, slot)
                   for slot in SLOTS):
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
                offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                f"Update: your family is no longer assigned for "
                f"{shift.shelter.name} on {shift.date:%b %d}.",
                reference_id=offer.id, program=shift.shelter.program,
                template_kind="confirmed", shift=shift)
    _sync_delivery_run(shift)
    _sync_party(shift)
    _sync_shift_status(shift)
    return affected


def notify_family(family, body, program=None, reference_id="", shift=None):
    return _notify_family(family, settings.WHATSAPP_CONFIRMED_TEMPLATE, body,
                   reference_id=reference_id, program=program,
                   template_kind="confirmed", shift=shift)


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


def respond_to_join_request(join, accept):
    """Host accepts/declines a party join request (app or action link).
    Accepting shares the address and records the join as service."""
    if join.status != JoinRequest.Status.PENDING:
        raise ValueError("This request was already answered.")
    if accept:
        party = join.party
        program = party.program or (
            party.shift.shelter.program if party.shift_id else None)
        if program is not None:
            from apps.programs.access import ensure_family_not_blocked

            ensure_family_not_blocked(program, join.family)
        if party.date < timezone.localdate():
            raise ValueError(
                "That cooking party has already happened.")
        if party.capacity_guests and (
                party.accepted_guest_count + join.guest_count
                > party.capacity_guests):
            raise ValueError("This cooking party is full.")
    join.responded_at = timezone.now()
    join.status = (JoinRequest.Status.ACCEPTED if accept
                   else JoinRequest.Status.DECLINED)
    join.save(update_fields=["status", "responded_at", "updated_at"])
    if accept:
        record_service_credit(
            join.family,
            join.party.shift.shelter if join.party.shift else None,
            join.party.date,
            ServiceRecord.Kind.COOKING_PARTY_JOIN,
            # One party cooks for the whole group: the guest's
            # service covers its total meals.
            join.party.total_meals or (
                group_total_meals(join.party.shift)
                if join.party.shift else 0),
            party=join.party, source="cooking_party")
    try:
        _notify_family(
            join.family, settings.WHATSAPP_PARTY_JOIN_TEMPLATE,
            f"Update: your request to join the cooking group on "
            f"Signup {join.party.date:%b %d} was "
            f"{'accepted' if accept else 'not accepted'}.",
            reference_id=join.id, program=join.party.program,
            template_kind="party_join", party=join.party,
            reference_type="party_join_request")
    except Exception:
        pass  # notification failure never undoes the host decision
    return join


# --- Signup lifecycle: Pics/details needed -> Ready -> Completed ---

def sunday_post_caption(shift, family_name=""):
    """Copy-paste FB/IG caption from host-submitted details.
    Grouped: one post on the primary, every shelter + its meals."""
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
        f"{shift.host_meal or 'a fresh meal'} for {meals} people "
        f"at {places}.",
    ]
    menu = ", ".join(m.name for m in shift.menu_items.all())
    if menu and not shift.host_meal:
        lines += ["", f"Menu: {menu}"]
    if shift.host_attendees:
        lines += ["", f"Cooking together: {shift.host_attendees}"]
    lines += ["", "Together We Serve Better.",
              "#Annalakshmi #SewaSeattle #FoodService"]
    return "\n".join(lines)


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


def host_submit_prefill(shift):
    """Prefill for the host-submit form (attendees / meal / meals).

    Already-submitted values win. Otherwise:
    - attendees: host family + accepted cook-together party guest
      families (family names only — this text lands in the public
      thank-you caption, so no member/minor names are prefilled);
      without a party, just the host family.
    - meal: the Signup menu, else the party menu.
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
    party = _primary_party(shift)

    attendee_names, attendees_source = [], "none"
    if (shift.host_attendees or "").strip():
        attendees, attendees_source = shift.host_attendees, "submitted"
        attendee_names = [n.strip() for n in attendees.split(",")
                          if n.strip()]
    else:
        if cook is not None and not is_placeholder_family_name(cook.name):
            attendee_names.append(display_name(cook.name))
        if party is not None:
            accepted = (party.join_requests
                        .filter(status=JoinRequest.Status.ACCEPTED)
                        .select_related("family").order_by("created_at"))
            for join in accepted:
                name = display_name(join.family.name)
                if name and name not in attendee_names:
                    attendee_names.append(name)
        attendees = ", ".join(attendee_names)
        attendees_source = "party" if len(attendee_names) > 1 else (
            "host_family" if attendee_names else "none")

    menu_names = [m.name for m in shift.menu_items.all()]
    meal_source = "menu" if menu_names else "none"
    if not menu_names and party is not None:
        menu_names = [m.name for m in party.menu_items.all()]
        meal_source = "party_menu" if menu_names else "none"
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
        "party_id": str(party.id) if party is not None else None,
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
    }


@transaction.atomic
def submit_host_details(shift, actor, attendees, meal, meals_count, family_name=""):
    """Host confirms pics/attendees/meal/meals on the PRIMARY ->
    Ready for post, propagated to linked shifts."""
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
    shift.save(update_fields=[
        "host_attendees", "host_meal", "host_meals_count",
        "host_submitted_at", "host_submitted_by", "status", "updated_at"])
    _propagate_status(shift)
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
    shift.posted_at = timezone.now()
    shift.posted_by = actor
    shift.status = Shift.Status.COMPLETED
    shift.save(update_fields=["posted_at", "posted_by", "status",
                              "updated_at"])
    _propagate_status(shift)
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
            cook, settings.WHATSAPP_SERVICE_COMPLETED_TEMPLATE, body,
            reference_id=shift.id, program=shift.shelter.program,
            template_kind="service_completed", shift=shift,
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


def _append_note(obj, kind, note, actor):
    stamp = timezone.localdate().isoformat()
    who = f" by {actor.phone}" if actor is not None else ""
    line = f"[{stamp} {kind}{who}] {str(note or '').strip()}".strip()
    obj.notes = (obj.notes + "\n" + line).strip() if obj.notes else line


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
                offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                notify_body, reference_id=shift.id,
                program=shift.shelter.program,
                template_kind="confirmed", shift=shift,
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
            cook, settings.WHATSAPP_CONFIRMED_TEMPLATE,
            f"Update: your family is no longer assigned for "
            f"{', '.join(g.shelter.name for g in grouped)} on "
            f"{primary.date:%b %d}. Thank you for being willing "
            f"to serve.",
            reference_id=primary.id, program=primary.shelter.program,
            template_kind="confirmed", shift=primary)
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
            _append_note(grouped_shift, kind,
                         note or f"{cook.name} did not show.", actor)
            grouped_shift.save(
                update_fields=["status", "notes", "updated_at"])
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
    _append_note(shift, kind,
                 note or f"{shift.shelter.name} closed.", actor)
    shift.save(update_fields=["status", "notes", "updated_at"])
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
    from datetime import timedelta
    wait = auto_scheduling_config(
        offer.shift.shelter.program, offer.family
    )["confirmation_wait_days"]
    return offer.offered_at + timedelta(days=wait)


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
    """Remind the offered family. Policy-checked like every send;
    on staging/local this is a console/simulation log only."""
    if offer.status != ShiftOffer.Status.OFFERED:
        raise ValueError("Only a waiting offer can be nudged.")
    shift = offer.shift
    return _notify_family(
        offer.family, settings.WHATSAPP_OFFER_TEMPLATE,
        f"Namaste {offer.family.name}! A gentle reminder: would your "
        f"family like to serve at {shift.shelter.name} on Sunday "
        f"{shift.date:%b %d}? Reply YES to accept or NO and we will "
        "suggest other Signups.",
        reference_id=offer.id, program=shift.shelter.program,
        template_kind="offer", shift=shift)


def withdraw_join_request(join):
    """Guest family withdraws/cancels its own ask; host is notified.
    An accepted guest cancelling also drops the service record made
    at accept time, so history/awards never count a no-show."""
    if join.status not in (JoinRequest.Status.PENDING,
                           JoinRequest.Status.ACCEPTED):
        raise ValueError("This ask is already closed.")
    was_accepted = join.status == JoinRequest.Status.ACCEPTED
    join.status = JoinRequest.Status.CANCELLED
    join.responded_at = timezone.now()
    join.save(update_fields=["status", "responded_at", "updated_at"])
    if was_accepted:
        ServiceRecord.objects.filter(
            family=join.family, party=join.party,
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN).delete()
    try:
        _notify_family(
            join.party.host_family, settings.WHATSAPP_PARTY_JOIN_TEMPLATE,
            f"Update: {join.family.name} withdrew their ask to join "
            f"the cooking group on Sunday {join.party.date:%b %d}.",
            reference_id=join.id, program=join.party.program,
            template_kind="party_join", party=join.party,
            reference_type="party_join_request")
    except Exception:
        pass
    return join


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
    shift.save(update_fields=[
        "notes", "host_attendees", "host_meal", "host_meals_count",
        "host_submitted_at", "host_submitted_by", "status",
        "updated_at"])
    _propagate_status(shift)
    return shift


# --- Daily auto-scheduling cron: expire stale offers, then scan
# enabled families whose one-week wait has passed and offer the next
# open Signup. Run by `python manage.py run_auto_scheduling` daily.
# Sends go through the normal policy-checked notify path; in
# console mode (local/tests) nothing real is sent. ---

def expire_stale_offers(now=None, today=None):
    """Expire pending offers older than OFFER_EXPIRY_DAYS or whose
    Signup has passed; reopen their Signups. Returns count."""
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
        shift = offer.shift
        if shift.status == Shift.Status.OFFERED and not shift.offers.filter(
                status__in=[ShiftOffer.Status.OFFERED,
                            ShiftOffer.Status.ACCEPTED]).exists():
            shift.status = Shift.Status.OPEN
            shift.save(update_fields=["status", "updated_at"])
    return len(stale)


def remind_waiting_offers(today=None):
    """Nudge families whose offer is still waiting, at the
    configured cadence (family override wins). One reminder per
    cadence window; cadence 0 means never. Returns count sent
    (console mode logs only)."""
    today = today or timezone.localdate()
    now = timezone.now()
    sent = 0
    waiting = (ShiftOffer.objects.filter(
        status=ShiftOffer.Status.OFFERED, shift__date__gte=today)
        .select_related("shift", "shift__shelter", "family"))
    for offer in waiting:
        program = offer.shift.shelter.program
        config = auto_scheduling_config(program, offer.family)
        cadence = config["reminder_cadence_days"]
        if not config["program_enabled"] or cadence <= 0:
            continue
        last = offer.last_offer_reminder_at or offer.offered_at
        if now - last < timedelta(days=cadence):
            continue
        if offer_expires_at(offer) <= now:
            continue
        try:
            nudge_offer(offer)
        except Exception:
            continue
        offer.last_offer_reminder_at = now
        offer.reminders_sent = (offer.reminders_sent or 0) + 1
        offer.save(update_fields=["last_offer_reminder_at",
                                  "reminders_sent", "updated_at"])
        sent += 1
    return sent


def run_daily_auto_scheduling(today=None, dry_run=False):
    """One cron pass. Returns a counts/reasons report (no names or
    phone numbers, safe to log).

    Order matters: expire first so a family whose offer went stale
    can be offered a later Signup in the same pass (the expired
    Signup itself is never re-offered to them). A family is scanned
    only when auto-scheduling is explicitly enabled, a main shelter
    is set, the one-week-after-last-party date has arrived, they
    hold no live offer/assignment, and they have not declined in
    the last DECLINE_COOLDOWN_DAYS. Signups are generated 12 weeks
    ahead at each enabled family's main shelter so a newly eligible
    family is not blocked by missing shift rows.
    """
    from apps.communications.models import WhatsAppOptIn
    from apps.programs.models import ProgramMembership

    today = today or timezone.localdate()
    report = {"expired": 0, "scanned": 0, "offered": 0,
              "skipped": {}, "dry_run": dry_run}

    def skip(reason):
        report["skipped"][reason] = report["skipped"].get(reason, 0) + 1

    report["reminded"] = 0
    if not dry_run:
        report["expired"] = expire_stale_offers(today=today)
        report["reminded"] = remind_waiting_offers(today=today)

    records = (WhatsAppOptIn.objects.filter(
        auto_scheduling_enabled=True, auto_scheduling_opted_out=False)
        .exclude(status=WhatsAppOptIn.Status.OPTED_OUT)
        .select_related("program", "family")
        .order_by("program_id", "family_id"))
    for record in records:
        program, family = record.program, record.family
        report["scanned"] += 1
        if not ProgramMembership.objects.filter(
                program=program, family=family,
                status=ProgramMembership.Status.ACTIVE).exists():
            skip("membership_not_active")
            continue
        main_shelter = main_shelter_for_family(program, family)
        if main_shelter is None or not main_shelter.is_active:
            skip("no_main_shelter")
            continue
        if not program.auto_scheduling_enabled:
            skip("program_auto_scheduling_off")
            continue
        eligibility = auto_scheduling_eligibility(
            program, family, today=today)
        if not eligibility["is_eligible"]:
            skip("waiting_one_week_after_party")
            continue
        if ShiftOffer.objects.filter(
                family=family, shift__date__gte=today,
                status__in=[ShiftOffer.Status.OFFERED,
                            ShiftOffer.Status.ACCEPTED]).exists():
            skip("already_offered_or_accepted")
            continue
        cooldown_start = today - timedelta(days=DECLINE_COOLDOWN_DAYS)
        if ShiftOffer.objects.filter(
                family=family, status=ShiftOffer.Status.DECLINED,
                responded_at__date__gte=cooldown_start).exists():
            skip("decline_cooldown")
            continue
        if dry_run:
            skip("would_offer")
            continue
        generate_shifts(main_shelter, weeks=12, start=today)
        result = offer_next_open_sunday_to_family(
            program, family, main_shelter, today=today)
        if result["created"]:
            report["offered"] += 1
        else:
            skip(result["reason"] or "not_offered")
    return report
