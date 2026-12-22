"""Fair scheduling, shift generation, offers/alternates, reminders.

Fairness idea (family-as-unit, target 2-3 services/year): prefer families
who have served least in the rolling last 12 months, whose last service was
longest ago, who live in the shelter's area (distance proxy), and who are
not in a post-decline cooldown. The score is explainable: every component
is returned so a coordinator can see *why* a family ranks where it does.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.communications.providers import send_whatsapp
from apps.families.models import Family

from .models import (
    CookingParty,
    DeliveryRun,
    JoinRequest,
    ReplacementRequest,
    ServiceRecord,
    Shift,
    ShiftOffer,
    WaitlistEntry,
)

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
            if fam.area and shelter.area and fam.area.lower() == shelter.area.lower():
                score += 20
                reasons.append(f"same area as shelter ({shelter.area})")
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
                    "manual-only (auto-scheduling opt-out): never "
                    "auto-offered, can manually pick shifts")
        ranked.append({"family": fam, "score": round(score, 2), "reasons": reasons,
                       "services_last_12m": services, "last_served": last,
                       "manual_only": manual_only})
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


def fix_non_sunday_shifts(shelters, today=None):
    """Move future non-Sunday shifts to the following Sunday. Idempotent.

    Service day is Sunday. Demo/staging data seeded with a wrong
    weekday (e.g. Saturday) is corrected in place so offers,
    applications and parties keep pointing at the same shift. If the
    target Sunday already has a shift for that shelter, the stray is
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
    """Offer an open shift to the best-ranked family (waitlist first)."""
    waiting = (WaitlistEntry.objects.filter(status=WaitlistEntry.Status.WAITING)
               .filter(Q(shelter=shift.shelter)
                       | Q(shelter__isnull=True,
                           program=shift.shelter.program))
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
        if cand.get("manual_only"):
            continue  # auto-scheduling opt-out: never auto-offered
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
                       reference_id=offer.id, program=shift.shelter.program,
                       template_kind="offer", shift=shift)
        return offer
    return None


def alternate_shifts(offer, limit=3):
    """Three other open Sundays to offer after a decline (same shelter first)."""
    # Alternates stay inside the same program.
    base = Shift.objects.filter(status=Shift.Status.OPEN, date__gt=timezone.localdate(),
                                shelter__program=offer.shift.shelter.program) \
        .exclude(pk=offer.shift_id).select_related("shelter").order_by("date")
    same = list(base.filter(shelter=offer.shift.shelter)[:limit])
    if len(same) < limit:
        same += list(base.exclude(shelter=offer.shift.shelter)[:limit - len(same)])
    return same[:limit]


def accept_offer(offer):
    """Family accepts an offer: assign its role slot (cook/delivery/both)."""
    assign_family(offer.shift, offer.family, offer.role, notify=False)
    offer.refresh_from_db()
    shift = offer.shift
    WaitlistEntry.objects.filter(family=offer.family, status=WaitlistEntry.Status.WAITING) \
        .update(status=WaitlistEntry.Status.PLACED)
    _notify_family(offer.family, settings.WHATSAPP_CONFIRMED_TEMPLATE,
                   f"Thank you! Your family is confirmed for {shift.shelter.name} "
                   f"on Sunday {shift.date:%b %d}. Reminders will follow.",
                   reference_id=offer.id, program=shift.shelter.program,
                   template_kind="confirmed", shift=shift)
    return offer


def decline_offer(offer, reason=""):
    offer.status = ShiftOffer.Status.DECLINED
    offer.responded_at = timezone.now()
    offer.decline_reason = reason or ""
    offer.save(update_fields=["status", "responded_at", "decline_reason", "updated_at"])
    if (offer.shift.status in (Shift.Status.OPEN, Shift.Status.OFFERED,
                               Shift.Status.ASSIGNED)
            and not offer.shift.offers.filter(
                status=ShiftOffer.Status.ACCEPTED).exists()):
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
    # Lifecycle: delivered Sunday waits for host pics/details, then
    # organizer post, only then Completed.
    shift.status = Shift.Status.WAITING_FOR_PICS
    shift.save(update_fields=["status", "updated_at"])
    # Cook and delivery may be different families; both served.
    served = {run.family_id: run.family}
    cook = slot_family(shift, "cook")
    if cook is not None:
        served[cook.id] = cook
    ShiftOffer.objects.filter(shift=shift, status=ShiftOffer.Status.ACCEPTED) \
        .update(status=ShiftOffer.Status.COMPLETED)
    for family in served.values():
        ServiceRecord.objects.get_or_create(
            family=family, shelter=shift.shelter, service_date=shift.date,
            kind=ServiceRecord.Kind.COOK_DELIVERY,
            defaults={"shift": shift,
                      "meals_served": run.meals_delivered or shift.meals_needed})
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
            log = _notify_family(offer.family, settings.WHATSAPP_REMINDER_1MONTH_TEMPLATE,
                           f"Reminder: your family cooks for {offer.shift.shelter.name} "
                           f"on Sunday {offer.shift.date:%b %d} (about a month away). "
                           f"Menu: {', '.join(m.name for m in offer.shift.menu_items.all()) or 'to be chosen'}. "
                           f"Need a substitute? Reply and we will help.",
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
                           f"this Sunday {offer.shift.date:%b %d}. "
                           f"Menu: {', '.join(m.name for m in offer.shift.menu_items.all()) or 'to be chosen'}. "
                           f"Need a substitute? Reply and we will help.",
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
            user=member.user, reference_type="program_intro",
            reference_id=record.id, program=program, template_kind="intro")
        if intro.status in ("sent", "dev"):
            record.intro_sent_at = timezone.now()
            record.save(update_fields=["intro_sent_at", "updated_at"])
    # Phone-only volunteers (no login account) get a secure action
    # link in the WhatsApp message: invite card, photo upload, and
    # join-request approval without the app. Generated at send time;
    # the console provider logs it in dev like any message body.
    if shift is not None or party is not None:
        from .action_links import create_action_link, family_has_login

        if not family_has_login(family):
            if party is None and shift is not None:
                party = shift.parties.order_by("created_at").first()
                if party is not None and party.host_family_id != family.id:
                    party = None
            _, _, url = create_action_link(
                family, party=party, shift=shift, program=program)
            body = (f"{body}\n\nNo app needed — your secure link to "
                    f"view the invite card, upload pictures, and "
                    f"approve join requests: {url}")
    # Sends from the shift program's own WhatsApp account when
    # configured; env account is the fallback (resolution.py).
    return send_whatsapp(member.phone, template, body=body,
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


def slot_open(shift, role):
    """True if every slot `role` covers is unfilled."""
    return all(slot_family(shift, slot) is None
               for slot in SLOTS if role_covers(role, slot))


def _sync_shift_status(shift):
    if shift.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED,
                        Shift.Status.WAITING_FOR_PICS,
                        Shift.Status.READY_FOR_POST):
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


def _sync_delivery_run(shift):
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


def _sync_party(shift):
    """Ensure a cooking party hosted by the cook family (invite card)."""
    cook = slot_family(shift, "cook")
    party = shift.parties.order_by("created_at").first()
    if cook is None:
        if party is not None and party.status == CookingParty.Status.OPEN:
            party.status = CookingParty.Status.CANCELLED
            party.save(update_fields=["status", "updated_at"])
            party.join_requests.filter(status="pending").update(
                status="cancelled")
        return None
    if party is None:
        party = CookingParty.objects.create(
            host_family=cook, program=shift.shelter.program, shift=shift,
            title=f"Cooking for {shift.shelter.name}",
            date=shift.date, start_time=shift.start_time,
            city=cook.city, area=cook.area,
            notes="Auto-created from the shift assignment; host can edit.")
        items = list(shift.menu_items.all())
        if not items:
            from .models import ShelterMenuSelection

            items = [sel.menu_item for sel in ShelterMenuSelection.objects
                     .filter(shelter=shift.shelter, is_active=True)
                     .select_related("menu_item")]
        if items:
            party.menu_items.set(items)
    if party is not None and list(shift.menu_items.all()):
        # Sunday menu is source of truth; invite card follows it.
        party.menu_items.set(shift.menu_items.all())
    if party is not None and party.host_family_id != cook.id:
        # New host: never carry the old host's private address over.
        party.host_family = cook
        party.address = ""
        party.city, party.area = cook.city, cook.area
        party.date = shift.date
        if party.status == CookingParty.Status.CANCELLED:
            party.status = CookingParty.Status.OPEN
        party.save()
    return party


@transaction.atomic
def assign_family(shift, family, role, actor=None, notify=True):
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
        raise ValueError("This Sunday is already past the confirmed stage.")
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
            offer.save(update_fields=["role", "updated_at"])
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
                    ShiftOffer.Status.ACCEPTED]).first() \
        or ShiftOffer(shift=shift, family=family, role=role)
    offer.status = ShiftOffer.Status.ACCEPTED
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
def unassign_slot(shift, role, actor=None, notify=True):
    """Remove whoever holds the given slot(s). Returns affected offers."""
    if role not in ShiftOffer.Role.values:
        raise ValueError(f"role must be one of {ShiftOffer.Role.values}")
    shift = Shift.objects.select_for_update().get(pk=shift.pk)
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
        ServiceRecord.objects.get_or_create(
            family=join.family,
            shelter=join.party.shift.shelter if join.party.shift else None,
            service_date=join.party.date,
            kind=ServiceRecord.Kind.COOKING_PARTY_JOIN,
            defaults={"party": join.party, "source": "cooking_party"})
    return join


# --- Sunday lifecycle: Waiting for pics -> Ready for post -> Completed ---

def sunday_post_caption(shift):
    """Copy-paste FB/IG caption from host-submitted details."""
    cook = slot_family(shift, "cook")
    from apps.core.utils import display_name
    family = display_name(cook.name) if cook else "Our volunteers"
    meals = shift.host_meals_count or shift.meals_needed
    lines = [
        f"Thank you, {family}!",
        "",
        f"On Sunday, {shift.date:%B %d}, they prepared "
        f"{shift.host_meal or 'a fresh meal'} for {meals} people "
        f"at {shift.shelter.name}.",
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
    name = str(family_name or "").strip()
    if is_placeholder_family_name(name):
        return
    cook = slot_family(shift, "cook")
    if cook is not None and is_placeholder_family_name(cook.name):
        cook.name = name
        cook.save(update_fields=["name", "updated_at"])


def _placeholder_family(shift):
    cook = slot_family(shift, "cook")
    return cook is None or is_placeholder_family_name(cook.name)


def host_submit_prefill(shift):
    """Prefill for the host-submit form (attendees / meal / meals).

    Already-submitted values win. Otherwise:
    - attendees: host family + accepted cook-together party guest
      families (family names only — this text lands in the public
      thank-you caption, so no member/minor names are prefilled);
      without a party, just the host family.
    - meal: the Sunday menu, else the party menu.
    - meals_count: delivery run's meals_delivered when recorded,
      else the Sunday's meals_needed target.
    `sources` says where each value came from so the client can
    label prefilled fields ("from your menu") and never present a
    guess as confirmed fact. Nothing here is saved.
    """
    from apps.core.utils import display_name

    cook = slot_family(shift, "cook")
    party = shift.parties.order_by("created_at").first()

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
    elif shift.meals_needed:
        meals_count, meals_source = shift.meals_needed, "meals_needed"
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
        "photo_count": shift.photos.count(),
        "checklist": checklist["items"],
        "missing": checklist["missing"],
        "sources": {"attendees": attendees_source, "meal": meal_source,
                    "meals_count": meals_source},
        "prefill": {"attendees": attendees, "meal": meal,
                    "meals_count": meals_count},
    }


def submit_host_details(shift, actor, attendees, meal, meals_count, family_name=""):
    """Host confirms pics/attendees/meal/meals -> Ready for post."""
    _apply_family_name(shift, family_name)
    if _placeholder_family(shift):
        raise ValueError(
            "Add your real family name first (family_name), so "
            "the thank-you post does not say 'My family'.")
    if shift.lifecycle_stage != Shift.Stage.WAITING_FOR_PICS:
        raise ValueError("This Sunday is not waiting for pics.")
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
    return shift


def confirm_sunday_posted(shift, actor, family_name=""):
    """Organizer copied caption, made FB/IG post -> Completed."""
    _apply_family_name(shift, family_name)
    if _placeholder_family(shift):
        raise ValueError(
            "Add the host family's real name before posting "
            "(family_name), so the thank-you post does not say "
            "'My family'.")
    if shift.lifecycle_stage != Shift.Stage.READY_FOR_POST:
        raise ValueError("This Sunday is not ready for post.")
    shift.posted_at = timezone.now()
    shift.posted_by = actor
    shift.status = Shift.Status.COMPLETED
    shift.save(update_fields=["posted_at", "posted_by", "status",
                              "updated_at"])
    return shift


# --- Waiting-for-pics chase (O4) ------------------------------------

def waiting_for_pics_checklist(shift):
    """What the organizer still needs from the host family.

    Mirrors submit_host_details' requirements exactly, so the
    checklist never says ready when submit would refuse (or the
    reverse): consented pics, attendees, meal, meals count, and a
    real (non-placeholder) family name.
    """
    cook = slot_family(shift, "cook")
    pics = shift.photos.filter(consent_confirmed=True).count()
    items = [
        {"key": "pics", "label": "Pictures (with consent)",
         "done": pics > 0,
         "detail": f"{pics} picture(s) uploaded" if pics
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
            "photo_count": shift.photos.count()}


def last_nudge_at(shift):
    from apps.communications.models import NotificationLog

    log = NotificationLog.objects.filter(
        reference_type="waiting_for_pics_nudge",
        reference_id=str(shift.id)).order_by("-created_at").first()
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
    if shift.lifecycle_stage != Shift.Stage.WAITING_FOR_PICS:
        raise ValueError("This Sunday is not waiting for pics.")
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
    body = (
        f"Namaste! Thank you for cooking for {shift.shelter.name} on "
        f"Sunday {shift.date:%b %d}. To share the thank-you post we "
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


# --- Sunday exceptions (O11b): host cancel / no-show / closure -----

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
    """Record one Sunday exception. Returns a summary dict.

    - host_cancel (future Sunday): free the cook slot (delivery too
      when the same family held both), cancel the cook-together
      party, Sunday returns to Needs a family so asks/alternates can
      fill it. Pending asks stay pending on purpose.
    - no_show (today/past, not yet served): Sunday cancelled, offers
      cancelled (never completed), no service record/award credit.
      Refused once delivery/service is recorded.
    - shelter_closure (this Sunday): Sunday cancelled, every live
      offer cancelled + notified, party/delivery cancelled.
    Completed/ready Sundays refuse all three: history is not rewritten.
    """
    if kind not in EXCEPTION_KINDS:
        raise ValueError(
            "kind must be host_cancel, no_show or shelter_closure.")
    shift = Shift.objects.select_for_update().select_related(
        "shelter", "shelter__program").get(pk=shift.pk)
    if shift.status in (Shift.Status.COMPLETED,
                        Shift.Status.READY_FOR_POST):
        raise ValueError(
            "This Sunday is already ready/completed; its history "
            "cannot be changed by an exception.")
    if shift.status == Shift.Status.CANCELLED:
        raise ValueError("This Sunday is already cancelled.")
    today = timezone.localdate()
    cook = slot_family(shift, "cook")
    summary = {"kind": kind, "shift_id": str(shift.id),
               "family_name": cook.name if cook else None}

    if kind == "host_cancel":
        if shift.date < today:
            raise ValueError(
                "That Sunday has passed. Record a no-show instead.")
        if cook is None:
            raise ValueError(
                "No host family is assigned to cancel. Assign a "
                "family, or record a shelter closure.")
        # unassign_slot syncs party (cancelled), delivery run and
        # status back to Needs a family, and notifies the family.
        # A family holding both jobs cancels both; a separate
        # delivery family keeps its job.
        delivery = slot_family(shift, "delivery")
        role = ("cook_delivery" if delivery is not None
                and delivery.id == cook.id else "cook")
        unassign_slot(shift, role, actor=actor)
        shift.refresh_from_db()
        _append_note(shift, kind, note or f"{cook.name} cancelled.",
                     actor)
        shift.save(update_fields=["notes", "updated_at"])
        summary["status"] = shift.status
        summary["lifecycle_stage"] = shift.lifecycle_stage
        return summary

    if kind == "no_show":
        if shift.date > today:
            raise ValueError(
                "That Sunday is still ahead. Record a host cancel "
                "instead, so another family can take it.")
        if cook is None:
            raise ValueError(
                "No host family was assigned, so this is not a "
                "no-show. Record a shelter closure to cancel it.")
        if ServiceRecord.objects.filter(shift=shift).exists() or \
                DeliveryRun.objects.filter(
                    shift=shift,
                    status__in=[DeliveryRun.Status.DELIVERED,
                                DeliveryRun.Status.CONFIRMED]).exists():
            raise ValueError(
                "Delivery/service is already recorded for this "
                "Sunday, so it cannot be a no-show.")
        _cancel_offers(shift)  # no message: organizer follows up
        _cancel_party_and_run(shift)
        shift.status = Shift.Status.CANCELLED
        _append_note(shift, kind,
                     note or f"{cook.name} did not show.", actor)
        shift.save(update_fields=["status", "notes", "updated_at"])
        summary.update(status=shift.status,
                       lifecycle_stage=shift.lifecycle_stage)
        return summary

    # shelter_closure for this Sunday.
    notified = _cancel_offers(
        shift,
        notify_body=(
            f"{shift.shelter.name} is closed on Sunday "
            f"{shift.date:%b %d}, so cooking is cancelled. Thank "
            f"you for being willing to serve; we will offer another "
            f"Sunday soon."))
    _cancel_party_and_run(shift)
    shift.applications.filter(status="pending").update(
        status="rejected",
        rejection_reason="Shelter closed that Sunday.")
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
    """Shelter closure/renovation: cancel upcoming unserved Sundays
    (families notified), optionally deactivate the shelter so it
    disappears from signup/scheduling until reopened in Edit shelter.
    Past/completed Sundays and history are untouched."""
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
