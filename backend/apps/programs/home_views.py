"""Role-first home summary: GET programs/{slug}/home-summary/

One program-scoped, role-checked payload driving the Home screen.
Sections are present only for roles the caller actually holds in this
program (global admin gets supervisor + coordinator over all shelters):

- volunteer: next/current assigned shift, pending offers, history
  (services, last served, award tier), future signups (applications,
  open signups), party-host actions.
- coordinator: per coordinated shelter — queue status (asks,
  pending applications, mapped volunteers), served/queued counts,
  next available slot, party-host pending actions, recognition posts
  pending approval.
- supervisor: program totals first (engaged volunteers, meals served
  last 12 months + all time, services), per-shelter status cards,
  pending actions, channel status, recent service.

Privacy: names/dates/counts only. No phones, addresses, DOB or social
IDs anywhere in this payload. Cross-program access is 404.
"""
from datetime import timedelta

from django.db.models import Count, Max, Q, Sum
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.communications.models import WhatsAppOptIn, WhatsAppSendBatchItem
from apps.core.permissions import get_user_family
from apps.core.utils import family_avatar_url, photo_public_url
from apps.recognition.models import RecognitionPost
from apps.recognition.services import award_rankings
from apps.shelters.models import Shelter
from apps.shifts.models import (
    CookingParty,
    JoinRequest,
    Photo,
    ServiceRecord,
    Shift,
    ShiftApplication,
    ShiftOffer,
)

from .models import DuplicatePhoneReview, ProgramMembership
from .permissions import coordinator_shelter_ids, roles_for_program
from .views import _program_or_404

HORIZON_DAYS = 56  # upcoming-fill window: next 8 Signups


def _shelter_ref(shelter):
    return {"id": str(shelter.id), "name": shelter.name,
            "city": shelter.city, "area": shelter.area}


def _open_roles(shift):
    """Roles still unfilled on a shift (accepted offers fill them)."""
    accepted = {o.role for o in shift.offers.all()
                if o.status == ShiftOffer.Status.ACCEPTED}
    if ShiftOffer.Role.COOK_DELIVERY in accepted:
        return []
    roles = []
    if ShiftOffer.Role.COOK not in accepted:
        roles.append("cook")
    if ShiftOffer.Role.DELIVERY not in accepted:
        roles.append("delivery")
    return roles


def _shift_ref(shift, role=None, offer_id=None):
    from apps.shifts.services import grouped_shifts, primary_of

    shift = primary_of(shift)
    grouped = grouped_shifts(shift)
    party = next(iter(shift.parties.all()), None)
    return {
        "shift_id": str(shift.id),
        "offer_id": str(offer_id) if offer_id else None,
        "date": shift.date.isoformat(),
        "start_time": shift.start_time.isoformat() if shift.start_time else None,
        "shelter": _shelter_ref(shift.shelter),
        "role": role,
        "meals_needed": shift.meals_needed,
        "total_meals": sum(g.meals_needed for g in grouped),
        "linked_shifts": [
            {"shift_id": str(g.id), "shelter_id": str(g.shelter_id),
             "name": g.shelter.name, "meals_needed": g.meals_needed}
            for g in grouped[1:]],
        "status": shift.status,
        "menu": [m.name for m in shift.menu_items.all()],
        "party_id": str(party.id) if party else None,
        "party_title": party.title if party else None,
        "open_roles": _open_roles(shift),
        "contributor_open": sum(
            1 for o in shift.offers.all()
            if o.status == ShiftOffer.Status.ACCEPTED
            and o.role == ShiftOffer.Role.CONTRIBUTOR) < 8,
        "contributor_count": sum(
            1 for o in shift.offers.all()
            if o.status == ShiftOffer.Status.ACCEPTED
            and o.role == ShiftOffer.Role.CONTRIBUTOR),
        # outside_app means the host handles the menu elsewhere;
        # it is never a missing-menu prompt.
        "needs_menu": bool(shift.parties.all())
        and shift.menu_mode != "outside_app"
        and not shift.menu_items.all(),
        "host_family_name": (party.host_family.name if party else None),
        "host_family_avatar_url": (
            family_avatar_url(party.host_family) if party else None),
    }


def _upcoming_shifts(program, shelter_ids=None, today=None, days=HORIZON_DAYS):
    today = today or timezone.localdate()
    # Primary Signups only; linked shelters ride on the primary.
    qs = (Shift.objects.filter(shelter__program=program, date__gte=today,
                               date__lte=today + timedelta(days=days),
                               primary_shift__isnull=True)
          .exclude(status=Shift.Status.CANCELLED)
          .select_related("shelter")
          .prefetch_related("offers", "menu_items", "parties__host_family__members__user",
                            "linked_shifts__shelter")
          .order_by("date", "shelter__name"))
    if shelter_ids is not None:
        qs = qs.filter(Q(shelter_id__in=shelter_ids)
                       | Q(linked_shifts__shelter_id__in=shelter_ids)) \
            .distinct()
    return list(qs)


def _for_shelter(shifts, shelter):
    """Primary Signups serving this shelter (as primary or linked)."""
    return [s for s in shifts if s.shelter_id == shelter.id or any(
        g.shelter_id == shelter.id for g in s.linked_shifts.all())]


def _next_available(shifts):
    for shift in shifts:
        if _open_roles(shift):
            return _shift_ref(shift)
    return None


def _party_pending(program, shelter_ids=None, host_family=None, today=None):
    """Party-host actions: join requests awaiting host, missing menu/photos."""
    today = today or timezone.localdate()
    qs = (CookingParty.objects.filter(program=program, date__gte=today)
          .exclude(status=CookingParty.Status.CANCELLED)
          .select_related("host_family", "shift__shelter")
          .prefetch_related("join_requests", "menu_items")
          .order_by("date"))
    if shelter_ids is not None:
        qs = qs.filter(Q(shift__shelter_id__in=shelter_ids)
                       | Q(shift__linked_shifts__shelter_id__in=
                           shelter_ids)).distinct()
    if host_family is not None:
        qs = qs.filter(host_family=host_family)
    items, join_pending, need_menu, need_photos = [], 0, 0, 0
    party_ids = [p.id for p in qs]
    photo_party_ids = set(Photo.objects.filter(party_id__in=party_ids)
                          .values_list("party_id", flat=True))
    for party in qs:
        pending = sum(1 for r in party.join_requests.all()
                      if r.status == JoinRequest.Status.PENDING)
        needs_menu = not party.menu_items.all() and not (
            party.shift_id and party.shift.menu_mode == "outside_app")
        # Photos are due after service; flag only past parties here via
        # the caller's window (upcoming parties cannot have photos yet).
        needs_photos = party.date < today and party.id not in photo_party_ids
        if pending or needs_menu or needs_photos:
            join_pending += pending
            need_menu += int(needs_menu)
            need_photos += int(needs_photos)
            items.append({
                "party_id": str(party.id),
                "shift_id": (str(party.shift_id)
                             if party.shift_id else None),
                "title": party.title,
                "date": party.date.isoformat(),
                "host_family_name": party.host_family.name,
                "shelter_name": (party.shift.shelter.name
                                 if party.shift_id else None),
                "pending_join_requests": pending,
                "needs_menu": needs_menu, "needs_photos": needs_photos,
            })
    return {"join_requests_pending": join_pending,
            "parties_needing_menu": need_menu,
            "parties_needing_photos": need_photos,
            "items": items[:10]}


def _lifecycle_items(program, shelter_ids=None):
    """Ready-for-post + waiting-for-pics Signups (organizer queue)."""
    from apps.shifts.services import (
        _placeholder_family,
        last_nudge_at,
        slot_family,
        sunday_post_caption,
        waiting_for_pics_checklist,
    )
    qs = (Shift.objects.filter(
        shelter__program=program, primary_shift__isnull=True,
        status__in=[Shift.Status.READY_FOR_POST,
                    Shift.Status.WAITING_FOR_PICS])
        .select_related("shelter")
        .prefetch_related("offers__family", "menu_items", "photos")
        .order_by("date"))
    if shelter_ids is not None:
        qs = qs.filter(Q(shelter_id__in=shelter_ids)
                       | Q(linked_shifts__shelter_id__in=shelter_ids)) \
            .distinct()
    ready, waiting = [], []
    for shift in qs:
        # Past Confirmed derives waiting; stored waiting rows only here,
        # derived ones added below via status assigned + past date.
        cook = slot_family(shift, "cook")
        checklist = waiting_for_pics_checklist(shift)
        nudged = last_nudge_at(shift)
        item = {
            "shift_id": str(shift.id), "date": shift.date.isoformat(),
            "shelter_name": shift.shelter.name,
            "shelter_id": str(shift.shelter_id),
            "family_name": cook.name if cook else None,
            "needs_family_name": _placeholder_family(shift),
            "stage": shift.lifecycle_stage,
            "checklist": checklist["items"],
            "missing": checklist["missing"],
            "last_nudged_at": nudged.isoformat() if nudged else None,
            "host_attendees": shift.host_attendees,
            "host_meal": shift.host_meal,
            "host_meals_count": shift.host_meals_count,
            "total_meals": shift.meals_needed + sum(
                g.meals_needed for g in shift.linked_shifts.all()),
            "linked_shifts": [
                {"shift_id": str(g.id), "name": g.shelter.name,
                 "meals_needed": g.meals_needed}
                for g in shift.linked_shifts.all()],
            "photo_count": shift.photos.count(),
            "consented_photo_count": shift.consented_photo_count,
            "caption": (sunday_post_caption(shift)
                        if shift.lifecycle_stage == "ready_for_post"
                        else None),
            "photos": [photo_public_url(ph)
                       for ph in shift.photos.all()
                       if ph.image or ph.image_url],
        }
        (ready if shift.lifecycle_stage == "ready_for_post"
         else waiting).append(item)
    # Derived waiting: past assigned, not yet submitted/completed.
    derived = (Shift.objects.filter(
        shelter__program=program, status=Shift.Status.ASSIGNED,
        primary_shift__isnull=True,
        date__lt=timezone.localdate())
        .select_related("shelter")
        .prefetch_related("offers__family", "photos").order_by("date"))
    if shelter_ids is not None:
        derived = derived.filter(
            Q(shelter_id__in=shelter_ids)
            | Q(linked_shifts__shelter_id__in=shelter_ids)).distinct()
    for shift in derived:
        cook = slot_family(shift, "cook")
        checklist = waiting_for_pics_checklist(shift)
        nudged = last_nudge_at(shift)
        waiting.append({
            "shift_id": str(shift.id), "date": shift.date.isoformat(),
            "shelter_name": shift.shelter.name,
            "shelter_id": str(shift.shelter_id),
            "family_name": cook.name if cook else None,
            "needs_family_name": _placeholder_family(shift),
            "stage": "waiting_for_pics",
            "checklist": checklist["items"],
            "missing": checklist["missing"],
            "last_nudged_at": nudged.isoformat() if nudged else None,
            "host_attendees": shift.host_attendees,
            "host_meal": shift.host_meal,
            "host_meals_count": shift.host_meals_count,
            "photo_count": shift.photos.count(),
            "consented_photo_count": shift.consented_photo_count,
            "caption": None,
            "photos": [photo_public_url(ph)
                       for ph in shift.photos.all()
                       if ph.image or ph.image_url]})
    waiting.sort(key=lambda i: i["date"])
    return ready, waiting


def _volunteer_section(program, family, today):
    offers = (ShiftOffer.objects.filter(
        family=family, shift__shelter__program=program,
        shift__date__gte=today,
        status__in=[ShiftOffer.Status.ACCEPTED, ShiftOffer.Status.OFFERED])
        .exclude(shift__primary_shift__isnull=False,
                 status=ShiftOffer.Status.ACCEPTED)
        .select_related("shift__shelter")
        .prefetch_related("shift__offers", "shift__menu_items", "shift__parties")
        .order_by("shift__date"))
    accepted = [o for o in offers if o.status == ShiftOffer.Status.ACCEPTED]
    pending = [o for o in offers if o.status == ShiftOffer.Status.OFFERED]
    next_shift = None
    if accepted:
        offer = accepted[0]
        next_shift = _shift_ref(offer.shift, role=offer.role, offer_id=offer.id)
        next_shift["replacement_requested"] = bool(
            offer.replacement_requested_at)
        next_shift["is_today"] = offer.shift.date == today

    since = today - timedelta(days=365)
    records = ServiceRecord.objects.filter(
        family=family, verified=True, shelter__program=program)
    agg = records.aggregate(
        total=Count("id"), meals=Sum("meals_served"),
        last=Max("service_date"))
    last12 = records.filter(service_date__gte=since).count()
    # Host Signups needing pics/details / ready for post are service
    # even before a ServiceRecord exists (record lands at delivery/
    # completion). Count them so history never reads 0 after serving.
    from apps.shifts.services import slot_family
    pending_shifts = []
    for shift in (Shift.objects.filter(
            shelter__program=program, date__lte=today,
            status__in=[Shift.Status.ASSIGNED,
                        Shift.Status.WAITING_FOR_PICS,
                        Shift.Status.READY_FOR_POST])
            .select_related("shelter").prefetch_related("offers__family")):
        cook = slot_family(shift, "cook")
        if cook and cook.id == family.id and not records.filter(
                shelter=shift.shelter,
                service_date=shift.date).exists():
            pending_shifts.append(shift)
    # Primary host_meals_count is the group total; linked shifts
    # then contribute nothing extra (else meals double-count).
    pending_meals = 0
    for s in pending_shifts:
        if s.is_linked:
            primary = s.primary_sunday
            if not primary.host_meals_count:
                pending_meals += s.meals_needed or 0
        else:
            pending_meals += s.host_meals_count or s.meals_needed or 0
    pending_last = max((s.date for s in pending_shifts), default=None)
    tier = None
    for row in award_rankings(program=program, today=today):
        if row["family_id"] == str(family.id):
            tier = row["tier"]
            break

    applications = (ShiftApplication.objects.filter(
        family=family, shift__shelter__program=program,
        shift__date__gte=today, status=ShiftApplication.Status.PENDING)
        .select_related("shift__shelter")
        .prefetch_related("shift__offers", "shift__menu_items", "shift__parties")
        .order_by("shift__date"))
    open_shifts = [s for s in _upcoming_shifts(program, today=today)
                   if _open_roles(s)][:5]
    # Issue #79 (Kamal, Dec 28): Home leads with the family's next
    # Signup and its history. Only when there is no next Signup and
    # no action left on the last one (pics/details, a pending offer
    # or application, party join requests) does Home show the next
    # 3 Signups needing a host or delivery. Menu is never a
    # needing-help reason here: it duplicates the host's own
    # Signup card actions.
    own_shift_ids = {o.shift_id for o in accepted}
    upcoming_3m = _upcoming_shifts(program, today=today, days=92)
    help_candidates = [s for s in upcoming_3m
                       if s.id not in own_shift_ids and _open_roles(s)][:3]
    joinable_shifts = []
    from apps.communications.optin import whatsapp_messages_enabled
    from apps.shifts.services import auto_scheduling_payload

    waiting_items = []
    for shift in pending_shifts:
        if shift.is_linked:
            continue
        if shift.lifecycle_stage != "waiting_for_pics":
            continue
        waiting_items.append({
            "shift_id": str(shift.id),
            "date": shift.date.isoformat(),
            "shelter_name": shift.shelter.name,
            "shelter_id": str(shift.shelter_id),
            "photo_count": shift.photos.count(),
            "consented_photo_count": shift.consented_photo_count,
            "total_meals": shift.meals_needed + sum(
                g.meals_needed for g in shift.linked_shifts.all()),
        })
    waiting_items.sort(key=lambda i: i["date"])
    party_actions = _party_pending(program, host_family=family,
                                   today=today)
    has_action = bool(
        next_shift or waiting_items or pending or len(applications)
        or party_actions["join_requests_pending"])
    help_shifts = [] if has_action else help_candidates
    # Last own Signup card (host/delivery on a primary Signup), so
    # the Home history link lands on a Mine month that has the card.
    # Imported service without a Signup does not count here.
    last_signup = ShiftOffer.objects.filter(
        family=family, shift__shelter__program=program,
        shift__primary_shift__isnull=True, shift__date__lt=today,
        role__in=[ShiftOffer.Role.COOK, ShiftOffer.Role.DELIVERY,
                  ShiftOffer.Role.COOK_DELIVERY],
        status__in=[ShiftOffer.Status.ACCEPTED,
                    ShiftOffer.Status.COMPLETED],
    ).exclude(shift__status=Shift.Status.CANCELLED).order_by(
        "-shift__date").values("shift_id", "shift__date").first()
    last_signup_date = (last_signup["shift__date"]
                        if last_signup else None)
    return {
        "family_name": family.name,
        "waiting_for_pics_items": waiting_items,
        # Read-only for the volunteer: mode + main shelter are set
        # by an organizer; no eligibility wait after the last
        # successful cooking party.
        "auto_scheduling": auto_scheduling_payload(
            program, family, today=today),
        "next_shift": next_shift,
        "pending_offers_count": len(pending),
        "pending_offers": [
            {**_shift_ref(o.shift, role=o.role, offer_id=o.id),
             "source": o.source,
             "expires_at": (o.expires_at.isoformat()
                            if o.expires_at else None)}
            for o in pending[:3]],
        "history": {
            "total_services": (agg["total"] or 0) + len(pending_shifts),
            "services_last_12m": last12 + sum(
                1 for s in pending_shifts if s.date >= since),
            "meals_served": (agg["meals"] or 0) + pending_meals,
            "last_served": max(
                [d for d in (agg["last"], pending_last) if d],
                default=None).isoformat() if (agg["last"] or pending_last)
                else None,
            "award_tier": tier,
            "pending_post_services": len(pending_shifts),
            "last_signup_date": (last_signup_date.isoformat()
                                 if last_signup_date else None),
            "last_signup_shift_id": (str(last_signup["shift_id"])
                                     if last_signup else None),
        },
        "future_signups": {
            "applications_pending": len(applications),
            "applications": [
                {**_shift_ref(a.shift, role=a.role),
                 "application_id": str(a.id), "status": a.status}
                for a in applications[:5]],
            "open_shifts": [_shift_ref(s) for s in open_shifts],
        },
        "party_actions": party_actions,
        "whatsapp_messages_enabled": whatsapp_messages_enabled(
            program, family),
        "help_signups": [_shift_ref(s) for s in help_shifts],
        "joinable_signups": [_shift_ref(s) for s in joinable_shifts],
    }


def _shelter_queue(shelter, today, since):
    applications = ShiftApplication.objects.filter(
        shift__shelter=shelter, shift__date__gte=today,
        status=ShiftApplication.Status.PENDING).count()
    mapped = shelter.volunteer_mappings.filter(
        is_active=True, eligible=True).count()
    served = ServiceRecord.objects.filter(
        shelter=shelter, verified=True, service_date__gte=since).aggregate(
        families=Count("family", distinct=True), services=Count("id"),
        meals=Sum("meals_served"))
    return {
        "queue": {"applications_pending": applications,
                  "mapped_volunteers": mapped,
                  "queued_volunteers": mapped},
        "served": {"families_served_last_12m": served["families"] or 0,
                   "services_last_12m": served["services"] or 0,
                   "meals_last_12m": served["meals"] or 0},
    }


def _coordinator_section(program, shelter_ids, today):
    since = today - timedelta(days=365)
    shelters = Shelter.objects.filter(
        id__in=shelter_ids, program=program, is_active=True).order_by("name")
    upcoming = _upcoming_shifts(program, shelter_ids=shelter_ids, today=today)
    rows, totals = [], {"applications_pending": 0,
                        "recognition_pending": 0, "party_join_pending": 0,
                        "unfilled_slots": 0, "ready_for_post": 0,
                        "waiting_for_pics": 0}
    ready_items, waiting_items = _lifecycle_items(program, shelter_ids)
    totals["ready_for_post"] = len(ready_items)
    totals["waiting_for_pics"] = len(waiting_items)
    for shelter in shelters:
        mine = _for_shelter(upcoming, shelter)
        unfilled = [s for s in mine if _open_roles(s)]
        party = _party_pending(program, shelter_ids=[shelter.id], today=today)
        recognition = RecognitionPost.objects.filter(
            shelter=shelter, status=RecognitionPost.Status.DRAFT)
        queue = _shelter_queue(shelter, today, since)
        rows.append({
            "shelter": _shelter_ref(shelter),
            **queue,
            "next_available_slot": _next_available(mine),
            "upcoming_shifts": len(mine),
            "upcoming_unfilled_count": len(unfilled),
            "party_host_pending": party,
            "recognition_pending_count": recognition.count(),
            "recognition_pending": [
                {"id": str(p.id), "title": p.title,
                 "shelter_name": shelter.name}
                for p in recognition.order_by("-created_at")[:5]],
        })
        totals["applications_pending"] += queue["queue"]["applications_pending"]
        totals["recognition_pending"] += recognition.count()
        totals["party_join_pending"] += party["join_requests_pending"]
        totals["unfilled_slots"] += len(unfilled)
    totals["pending_actions"] = (
        totals["applications_pending"] + totals["recognition_pending"]
        + totals["party_join_pending"] + totals["ready_for_post"]
        + totals["waiting_for_pics"])
    return {"shelters": rows, "totals": totals,
            "ready_for_post_items": ready_items,
            "waiting_for_pics_items": waiting_items}


def _supervisor_section(program, today):
    since = today - timedelta(days=365)
    shelters = list(Shelter.objects.filter(program=program, is_active=True)
                    .order_by("name"))
    upcoming = _upcoming_shifts(program, today=today)
    records = ServiceRecord.objects.filter(
        verified=True, shelter__program=program)
    totals_agg = records.aggregate(
        services=Count("id"), meals=Sum("meals_served"),
        families=Count("family", distinct=True), last=Max("service_date"))
    last12 = records.filter(service_date__gte=since).aggregate(
        services=Count("id"), meals=Sum("meals_served"),
        families=Count("family", distinct=True))
    # Engaged = active member families who served in the last 12
    # months OR hold a future accepted signup / pending ask.
    active_family_ids = set(ProgramMembership.objects.filter(
        program=program, status=ProgramMembership.Status.ACTIVE)
        .values_list("family_id", flat=True))
    engaged_ids = set(records.filter(service_date__gte=since)
                      .values_list("family_id", flat=True))
    engaged_ids |= set(ShiftOffer.objects.filter(
        shift__shelter__program=program, shift__date__gte=today,
        status=ShiftOffer.Status.ACCEPTED).values_list("family_id", flat=True))
    engaged_ids |= set(ShiftApplication.objects.filter(
        shift__shelter__program=program, shift__date__gte=today,
        status=ShiftApplication.Status.PENDING)
        .values_list("family_id", flat=True))
    engaged = len(active_family_ids & engaged_ids)

    optins = WhatsAppOptIn.objects.filter(program=program)
    whatsapp = {status: optins.filter(status=status).count()
                for status in WhatsAppOptIn.Status.values}
    # Auto-scheduling off (default, organizer has not enabled it,
    # or opted out) among families with an opt-in record.
    whatsapp["manual_only"] = optins.exclude(
        auto_scheduling_enabled=True,
        auto_scheduling_opted_out=False).count()

    shelter_rows = []
    for shelter in shelters:
        mine = _for_shelter(upcoming, shelter)
        unfilled = [s for s in mine if _open_roles(s)]
        coordinators = shelter.coordinator_assignments.filter(
            is_active=True).select_related("user")
        queue = _shelter_queue(shelter, today, since)
        last_service = records.filter(shelter=shelter).aggregate(
            last=Max("service_date"), meals=Sum("meals_served"))["last"]
        meals_all = records.filter(shelter=shelter).aggregate(
            meals=Sum("meals_served"))["meals"] or 0
        attention = []
        if not coordinators:
            attention.append("No organizer yet")
        if unfilled and unfilled[0].date <= today + timedelta(days=14):
            attention.append(
                f"Unfilled shift {unfilled[0].date.isoformat()}")
        if not mine:
            attention.append("No upcoming shifts published")
        shelter_rows.append({
            "shelter": _shelter_ref(shelter),
            "coordinators": [c.user.name or "Organizer"
                             for c in coordinators],
            "has_coordinator": bool(coordinators),
            "next_service_date": mine[0].date.isoformat() if mine else None,
            "next_available_slot": _next_available(mine),
            "upcoming_shifts": len(mine),
            "upcoming_unfilled_count": len(unfilled),
            "filled_upcoming_count": len(mine) - len(unfilled),
            **queue,
            "meals_all_time": meals_all,
            "last_service_date": (last_service.isoformat()
                                  if last_service else None),
            "attention": attention,
        })

    config = getattr(program, "channel_config", None)
    channels = {
        "whatsapp_enabled": bool(config and config.whatsapp_enabled),
        "whatsapp_display_number": (config.whatsapp_display_number
                                    if config else ""),
        "facebook_enabled": bool(config and config.facebook_enabled),
        "facebook_handle": config.facebook_handle if config else "",
        "instagram_enabled": bool(config and config.instagram_enabled),
        "instagram_handle": config.instagram_handle if config else "",
        "posting_mode": config.posting_mode if config else "dry_run",
    }
    pending = {
        "recognition_drafts": RecognitionPost.objects.filter(
            program=program, status=RecognitionPost.Status.DRAFT).count(),
        "applications_pending": ShiftApplication.objects.filter(
            shift__shelter__program=program, shift__date__gte=today,
            status=ShiftApplication.Status.PENDING).count(),
        "duplicate_reviews_open": DuplicatePhoneReview.objects.filter(
            program=program,
            status=DuplicatePhoneReview.Status.OPEN).count()
        if hasattr(DuplicatePhoneReview.Status, "OPEN") else 0,
        "party_join_pending": JoinRequest.objects.filter(
            party__program=program, party__date__gte=today,
            status=JoinRequest.Status.PENDING).count(),
        "unfilled_slots_next_8_weeks": sum(
            1 for s in upcoming if _open_roles(s)),
        "shelters_needing_attention": sum(
            1 for r in shelter_rows if r["attention"]),
    }
    ready_items, waiting_items = _lifecycle_items(program)
    pending["ready_for_post"] = len(ready_items)
    pending["waiting_for_pics"] = len(waiting_items)
    pending["pending_actions"] = (
        pending["recognition_drafts"] + pending["applications_pending"]
        + pending["duplicate_reviews_open"] + pending["party_join_pending"]
        + pending["ready_for_post"] + pending["waiting_for_pics"])
    recent = records.select_related("family", "shelter").order_by(
        "-service_date")[:5]
    return {
        "totals": {
            "engaged_volunteers": engaged,
            "engaged_definition": (
                "Active volunteer families who served in the last "
                "12 months or hold a future signup or pending ask."),
            "active_volunteers": len(active_family_ids),
            "meals_served_last_12m": last12["meals"] or 0,
            "meals_served_all_time": totals_agg["meals"] or 0,
            "services_last_12m": last12["services"] or 0,
            "services_all_time": totals_agg["services"] or 0,
            "families_served_last_12m": last12["families"] or 0,
            "shelters": len(shelters),
            "whatsapp_opt_in": whatsapp,
        },
        "shelters": shelter_rows,
        "pending": pending,
        "ready_for_post_items": ready_items,
        "waiting_for_pics_items": waiting_items,
        "channels": channels,
        "recent_service": [{
            "date": r.service_date.isoformat(),
            "shelter_name": r.shelter.name if r.shelter else None,
            "family_name": r.family.name, "kind": r.kind,
            "meals_served": r.meals_served,
        } for r in recent],
    }


class ProgramHomeSummaryView(APIView):
    """GET programs/{slug}/home-summary/ — role-first Home payload."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request, slug):
        program = _program_or_404(request, slug)
        today = timezone.localdate()
        roles = roles_for_program(request.user, program)
        is_admin = roles["is_admin"]
        payload = {
            "program": {"slug": program.slug, "name": program.name,
                        "brand_name": program.brand_name},
            "roles": roles["roles"],
            # Two-level presentation (Organizer vs Volunteer); the
            # coordinator/supervisor sections below stay internal
            # scope detail, never user-facing titles.
            "display_role": roles["display_role"],
            "display_role_label": roles["display_role_label"],
            "is_organizer": roles["is_organizer"],
            "can_manage_setup": roles["can_manage_setup"],
            "organizer_shelter_ids": roles["organizer_shelter_ids"],
            "date": today.isoformat(),
            "volunteer": None, "coordinator": None, "supervisor": None,
        }
        family = get_user_family(request.user)
        if roles["is_volunteer"] and family is not None:
            payload["volunteer"] = _volunteer_section(program, family, today)
        if roles["is_coordinator"] or is_admin:
            shelter_ids = (list(Shelter.objects.filter(
                program=program, is_active=True).values_list("id", flat=True))
                if is_admin else coordinator_shelter_ids(request.user, program))
            payload["coordinator"] = _coordinator_section(
                program, shelter_ids, today)
        if roles["is_supervisor"] or is_admin:
            payload["supervisor"] = _supervisor_section(program, today)
        if roles["is_organizer"] or is_admin:
            scoped = None if (roles["is_supervisor"] or is_admin) \
                else coordinator_shelter_ids(request.user, program)
            payload["attention"] = _attention_counts(
                program, scoped, today)
        else:
            payload["attention"] = None
        return Response(payload)


def _attention_counts(program, shelter_ids, today):
    """One exact count set for organizer attention lines and
    Manage/Setup badges. shelter_ids None = whole program
    (setup access); otherwise scoped to the organizer's shelters,
    with program-wide family counts only for setup access."""
    from apps.core.utils import is_placeholder_family_name
    upcoming = _upcoming_shifts(program, shelter_ids=shelter_ids,
                                today=today)
    unfilled_14d = sum(
        1 for sh in upcoming
        if sh.date <= today + timedelta(days=14) and _open_roles(sh))
    ready_items, waiting_items = _lifecycle_items(program, shelter_ids)
    apps_qs = ShiftApplication.objects.filter(
        shift__shelter__program=program, shift__date__gte=today,
        status=ShiftApplication.Status.PENDING)
    party_qs = JoinRequest.objects.filter(
        party__program=program, party__date__gte=today,
        status=JoinRequest.Status.PENDING)
    recog_qs = RecognitionPost.objects.filter(program=program)
    if shelter_ids is not None:
        apps_qs = apps_qs.filter(shift__shelter_id__in=shelter_ids)
        party_qs = party_qs.filter(
            Q(party__shift__shelter_id__in=shelter_ids)
            | Q(party__shift__linked_shifts__shelter_id__in=shelter_ids)
            ).distinct()
        recog_qs = recog_qs.filter(shelter_id__in=shelter_ids)
    counts = {
        "applications_pending": apps_qs.count(),
        "ready_for_post": len(ready_items),
        "waiting_for_pics": len(waiting_items),
        "recognition_drafts": recog_qs.filter(
            status=RecognitionPost.Status.DRAFT).count(),
        "approved_unpublished": recog_qs.filter(
            status=RecognitionPost.Status.APPROVED).count(),
        "party_join_pending": party_qs.count(),
        "unfilled_14d": unfilled_14d,
        "duplicate_reviews_open": DuplicatePhoneReview.objects.filter(
            program=program,
            status=DuplicatePhoneReview.Status.OPEN).count()
        if hasattr(DuplicatePhoneReview.Status, "OPEN") else 0,
        "auto_scheduling_requests": 0,
        "needs_name": 0,
        "inactive": 0,
        "claim_conflicts_open": 0,
        "welcome_waiting": 0,
    }
    if shelter_ids is None:
        counts["auto_scheduling_requests"] = WhatsAppOptIn.objects.filter(
            program=program,
            auto_scheduling_requested_at__isnull=False,
            auto_scheduling_enabled=False).count()
        memberships = ProgramMembership.objects.filter(
            program=program, status=ProgramMembership.Status.ACTIVE
        ).select_related("family")
        counts["welcome_waiting"] = WhatsAppSendBatchItem.objects.filter(
            batch__program=program,
            status=WhatsAppSendBatchItem.Status.QUEUED).count()
        counts["needs_name"] = sum(
            1 for m in memberships
            if is_placeholder_family_name(m.family.name))
        # Inactive matches the Volunteers screen: no Signup held
        # ahead and none served in the last 3 months.
        since = today - timedelta(days=90)
        active_ids = set(ServiceRecord.objects.filter(
            shelter__program=program, verified=True,
            service_date__gte=since).values_list("family_id", flat=True))
        active_ids |= set(ShiftOffer.objects.filter(
            shift__shelter__program=program, shift__date__gte=today,
            status=ShiftOffer.Status.ACCEPTED).values_list(
                "family_id", flat=True))
        counts["inactive"] = sum(
            1 for m in memberships if m.family_id not in active_ids)
        try:
            from apps.accounts.models import VolunteerClaimConflict
            counts["claim_conflicts_open"] = \
                VolunteerClaimConflict.objects.filter(
                    programs=program, status="open").distinct().count()
        except Exception:
            counts["claim_conflicts_open"] = 0
    counts["total"] = sum(counts.values())
    return counts
