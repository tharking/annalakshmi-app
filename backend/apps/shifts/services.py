"""Fair scheduling, shift generation, offers/alternates, reminders.

Fairness idea (family-as-unit, target 2-3 services/year): prefer families
who have served least in the rolling last 12 months, whose last service was
longest ago, who live in the shelter's area (distance proxy), and who are
not in a post-decline cooldown. The score is explainable: every component
is returned so a coordinator can see *why* a family ranks where it does.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.communications.providers import send_whatsapp
from apps.families.models import Family

from .models import DeliveryRun, ServiceRecord, Shift, ShiftOffer, WaitlistEntry

DECLINE_COOLDOWN_DAYS = 30
TARGET_MIN, TARGET_MAX = 2, 3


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
    families = list(qs)
    stats = _family_stats([f.id for f in families], today)
    cooldown_since = timezone.now() - timedelta(days=DECLINE_COOLDOWN_DAYS)
    recent_declines = set(ShiftOffer.objects.filter(
        family_id__in=[f.id for f in families], status=ShiftOffer.Status.DECLINED,
        responded_at__gte=cooldown_since).values_list("family_id", flat=True))
    upcoming = set(ShiftOffer.objects.filter(
        family_id__in=[f.id for f in families], status=ShiftOffer.Status.ACCEPTED,
        shift__date__gte=today).values_list("family_id", flat=True))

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
            if fam.preferred_shelter_id == shelter.id:
                score += 25
                reasons.append(f"prefers {shelter.name}")
            if fam.area and shelter.area and fam.area.lower() == shelter.area.lower():
                score += 20
                reasons.append(f"same area as shelter ({shelter.area})")
        if fam.id in recent_declines:
            score -= 50
            reasons.append(f"declined within {DECLINE_COOLDOWN_DAYS} days (cooldown)")
        if fam.id in upcoming:
            score -= 60
            reasons.append("already has an upcoming accepted shift")
        ranked.append({"family": fam, "score": round(score, 2), "reasons": reasons,
                       "services_last_12m": services, "last_served": last})
    return sorted(ranked, key=lambda r: (-r["score"], r["family"].name))


def next_sundays(start, count):
    """The next `count` Sundays on/after start (start itself if it is Sunday)."""
    offset = (6 - start.weekday()) % 7  # Monday=0 ... Sunday=6
    first = start + timedelta(days=offset)
    return [first + timedelta(weeks=i) for i in range(count)]


def generate_shifts(shelter, weeks=12, start=None):
    """Create missing Sunday shifts for a shelter. Idempotent."""
    start = start or timezone.localdate()
    created = []
    for sunday in next_sundays(start, weeks):
        shift, was_created = Shift.objects.get_or_create(
            shelter=shelter, date=sunday,
            defaults={"meals_needed": shelter.meals_needed})
        if was_created:
            created.append(shift)
    return created


def offer_shift_to_next_family(shift, exclude_family_ids=()):
    """Offer an open shift to the best-ranked family (waitlist first)."""
    waiting = (WaitlistEntry.objects.filter(status=WaitlistEntry.Status.WAITING)
               .filter(Q(shelter=shift.shelter) | Q(shelter__isnull=True))
               .exclude(family_id__in=exclude_family_ids).order_by("created_at"))
    ranked = rank_families(shelter=shift.shelter)
    rank_by_id = {r["family"].id: r for r in ranked}
    # Waitlisted families jump the queue (they asked), ordered by fairness score.
    candidates = [rank_by_id[w.family_id] for w in waiting if w.family_id in rank_by_id]
    candidates.sort(key=lambda r: -r["score"])
    if not candidates:
        candidates = [r for r in ranked if r["family"].id not in exclude_family_ids]
    for cand in candidates:
        fam = cand["family"]
        if ShiftOffer.objects.filter(shift=shift, family=fam,
                                     status__in=["offered", "accepted"]).exists():
            continue
        offer = ShiftOffer.objects.create(shift=shift, family=fam)
        shift.status = Shift.Status.OFFERED
        shift.save(update_fields=["status", "updated_at"])
        _notify_family(fam, settings.WHATSAPP_OFFER_TEMPLATE,
                       f"Namaste {fam.name}! Would your family like to cook + deliver "
                       f"for {shift.shelter.name} on Sunday {shift.date:%b %d}? "
                       f"Reply YES to accept or NO and we will suggest 3 other Sundays.",
                       reference_id=offer.id)
        return offer
    return None


def alternate_shifts(offer, limit=3):
    """Three other open Sundays to offer after a decline (same shelter first)."""
    base = Shift.objects.filter(status=Shift.Status.OPEN, date__gt=timezone.localdate()) \
        .exclude(pk=offer.shift_id).select_related("shelter").order_by("date")
    same = list(base.filter(shelter=offer.shift.shelter)[:limit])
    if len(same) < limit:
        same += list(base.exclude(shelter=offer.shift.shelter)[:limit - len(same)])
    return same[:limit]


def accept_offer(offer):
    offer.status = ShiftOffer.Status.ACCEPTED
    offer.responded_at = timezone.now()
    offer.save(update_fields=["status", "responded_at", "updated_at"])
    shift = offer.shift
    shift.status = Shift.Status.ASSIGNED
    shift.save(update_fields=["status", "updated_at"])
    DeliveryRun.objects.get_or_create(shift=shift, defaults={"family": offer.family})
    WaitlistEntry.objects.filter(family=offer.family, status=WaitlistEntry.Status.WAITING) \
        .update(status=WaitlistEntry.Status.PLACED)
    _notify_family(offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                   f"Thank you! Your family is confirmed for {shift.shelter.name} "
                   f"on Sunday {shift.date:%b %d}. Reminders will follow.",
                   reference_id=offer.id)
    return offer


def decline_offer(offer, reason=""):
    offer.status = ShiftOffer.Status.DECLINED
    offer.responded_at = timezone.now()
    offer.decline_reason = reason or ""
    offer.save(update_fields=["status", "responded_at", "decline_reason", "updated_at"])
    if not offer.shift.offers.filter(status=ShiftOffer.Status.ACCEPTED).exists():
        offer.shift.status = Shift.Status.OPEN
        offer.shift.save(update_fields=["status", "updated_at"])
    return alternate_shifts(offer)


def complete_delivery(run, meals=None):
    """Mark delivered and record verified service for awards/fairness."""
    run.status = DeliveryRun.Status.DELIVERED
    run.delivered_at = timezone.now()
    if meals is not None:
        run.meals_delivered = meals
    run.save(update_fields=["status", "delivered_at", "meals_delivered", "updated_at"])
    shift = run.shift
    shift.status = Shift.Status.COMPLETED
    shift.save(update_fields=["status", "updated_at"])
    ShiftOffer.objects.filter(shift=shift, family=run.family,
                              status=ShiftOffer.Status.ACCEPTED) \
        .update(status=ShiftOffer.Status.COMPLETED)
    ServiceRecord.objects.get_or_create(
        family=run.family, shelter=shift.shelter, service_date=shift.date,
        kind=ServiceRecord.Kind.COOK_DELIVERY,
        defaults={"shift": shift, "meals_served": run.meals_delivered or shift.meals_needed})
    return run


def send_due_reminders(today=None):
    """1-month and 1-week reminders for accepted offers. Returns count sent.

    Run daily from cron / a management command in production.
    """
    today = today or timezone.localdate()
    sent = 0
    offers = ShiftOffer.objects.filter(
        status=ShiftOffer.Status.ACCEPTED, shift__date__gte=today).select_related(
        "shift", "shift__shelter", "family")
    for offer in offers:
        days = (offer.shift.date - today).days
        if days <= 30 and offer.reminder_1month_sent_at is None:
            _notify_family(offer.family, settings.WHATSAPP_REMINDER_1MONTH_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"on Sunday {offer.shift.date:%b %d} (about a month away). "
                           f"Need a replacement? Reply and we will help.",
                           reference_id=offer.id)
            offer.reminder_1month_sent_at = timezone.now()
            offer.save(update_fields=["reminder_1month_sent_at", "updated_at"])
            sent += 1
        if days <= 7 and offer.reminder_1week_sent_at is None:
            _notify_family(offer.family, settings.WHATSAPP_REMINDER_1WEEK_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"this Sunday {offer.shift.date:%b %d}. "
                           f"Need a replacement? Reply and we will help.",
                           reference_id=offer.id)
            offer.reminder_1week_sent_at = timezone.now()
            offer.save(update_fields=["reminder_1week_sent_at", "updated_at"])
            sent += 1
    return sent


def request_replacement(offer):
    """Family can no longer serve: free the shift and offer it to the next family."""
    offer.replacement_requested_at = timezone.now()
    offer.status = ShiftOffer.Status.CANCELLED
    offer.save(update_fields=["replacement_requested_at", "status", "updated_at"])
    offer.shift.status = Shift.Status.OPEN
    offer.shift.save(update_fields=["status", "updated_at"])
    DeliveryRun.objects.filter(shift=offer.shift, family=offer.family).delete()
    return offer_shift_to_next_family(offer.shift, exclude_family_ids=[offer.family_id])


def _notify_family(family, template, body, reference_id=""):
    member = family.members.filter(is_primary=True).exclude(phone="").first() \
        or family.members.exclude(phone="").first()
    if member and member.phone:
        send_whatsapp(member.phone, template, body=body,
                      user=member.user, reference_type="shift_offer",
                      reference_id=reference_id)
