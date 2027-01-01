"""Organizer manually records a Signup (Kamal, Jan 1 2027).

One form for a WhatsApp-arranged Sunday: day, shelters, team,
pics. No status picker — outcome derives from date + team + pics:
past+host+pics Ready for post, past+host Pics needed (credit
recorded), future/today+host Confirmed, future no host Needs a
family. Existing same-day shelter Signups are reused/grouped,
never duplicated; a different existing host is a hard stop.
"""
from datetime import date as date_cls

from django.db import transaction
from django.utils import timezone

from apps.core.test_families import show_test_data
from apps.core.utils import is_placeholder_family_name, normalize_phone
from apps.core.validation import MAX_MEALS_NEEDED, uuid_value, whole_number
from apps.families.models import Family, FamilyMember
from apps.programs.access import ensure_family_not_blocked, family_blocked
from apps.programs.models import ProgramMembership
from apps.programs.permissions import can_coordinate_shelter, can_manage_program
from apps.shelters.models import Shelter

from . import services
from .models import Photo, ServiceRecord, Shift, ShiftOffer


class ManualRecordError(ValueError):
    def __init__(self, detail, status=400, code=None):
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.code = code


def _family(program, family_id, request, label):
    if not family_id:
        return None
    family = Family.objects.filter(
        pk=uuid_value(family_id, label), is_active=True,
        program_memberships__program=program,
        program_memberships__status=ProgramMembership.Status.ACTIVE,
    ).distinct().first()
    if family is None:
        raise ManualRecordError(
            f"{label} must be an active member family of this program.")
    if family.is_demo and not show_test_data(request):
        raise ManualRecordError(
            f"{label} is a test family. Turn on Profile debug to "
            "record a Signup for a test family.")
    if family_blocked(program, family):
        raise ManualRecordError(
            f"{family.name} is blocked in this program and cannot "
            "be assigned.", status=403, code="blocked_number")
    return family


def _new_family(program, payload, request, label):
    if not isinstance(payload, dict):
        raise ManualRecordError(f"{label} new family must be an object.")
    if not can_manage_program(request.user, program):
        raise ManualRecordError(
            "Only a program organizer with setup access can add a "
            "new family here. Pick an existing family, or ask a "
            "setup organizer to add them first.", status=403)
    name = str(payload.get("name") or "").strip()
    if not name or is_placeholder_family_name(name):
        raise ManualRecordError(
            f"{label} new family needs the family's real name.")
    phone = normalize_phone(payload.get("phone") or "")
    if phone and len(phone) < 11:
        raise ManualRecordError(f"{label} phone is not valid.")
    if phone:
        member = FamilyMember.objects.filter(phone=phone) \
            .select_related("family").first()
        if member is not None:
            # One number, one family: reuse, never duplicate.
            family = member.family
            if family.is_demo and not show_test_data(request):
                raise ManualRecordError(
                    f"{label} phone belongs to a test family. Turn "
                    "on Profile debug first.")
            ProgramMembership.objects.update_or_create(
                program=program, family=family,
                defaults={"status": ProgramMembership.Status.ACTIVE,
                          "joined_via": "supervisor",
                          "added_by": request.user})
            return family
    family = Family.objects.create(name=name)
    FamilyMember.objects.create(
        family=family, user=None, name=name,
        relationship=FamilyMember.Relationship.SELF,
        phone=phone or "", is_primary=True,
        profile_details_source="supervisor_create")
    ProgramMembership.objects.create(
        program=program, family=family,
        status=ProgramMembership.Status.ACTIVE,
        joined_via="supervisor", added_by=request.user)
    return family


def _resolve_team(program, data, request):
    def one(id_key, new_key, label):
        if data.get(id_key) and data.get(new_key):
            raise ManualRecordError(
                f"Pick an existing {label} family or add a new one, "
                "not both.")
        if data.get(new_key):
            return _new_family(program, data[new_key], request, label)
        return _family(program, data.get(id_key), request, label)

    host = one("host_family_id", "new_host_family", "Host")
    delivery = one("delivery_family_id", "new_delivery_family",
                   "Delivery")
    contributor_ids = data.get("contributor_family_ids") or []
    if not isinstance(contributor_ids, list) or len(contributor_ids) > 20:
        raise ManualRecordError(
            "contributor_family_ids must be a list of at most 20.")
    contributors = []
    seen = set()
    for family_id in contributor_ids:
        family = _family(program, family_id, request, "Contributor")
        if family.id not in seen:
            seen.add(family.id)
            contributors.append(family)
    new_contributors = data.get("new_contributor_families") or []
    if not isinstance(new_contributors, list) \
            or len(new_contributors) > 20:
        raise ManualRecordError(
            "new_contributor_families must be a list of at most 20.")
    for payload in new_contributors:
        family = _new_family(program, payload, request, "Contributor")
        if family.id not in seen:
            seen.add(family.id)
            contributors.append(family)
    # Host/delivery already on team; contributor chip auto-removed.
    team_ids = {f.id for f in (host, delivery) if f is not None}
    contributors = [f for f in contributors if f.id not in team_ids]
    return host, delivery, contributors


@transaction.atomic
def record_manual_signup(program, data, request):
    if not isinstance(data, dict):
        raise ManualRecordError("Send the Signup details as an object.")
    try:
        signup_date = date_cls.fromisoformat(str(data.get("date") or ""))
    except ValueError:
        raise ManualRecordError("date must be YYYY-MM-DD.") from None
    today = timezone.localdate()
    is_past = signup_date < today

    shelter_rows = data.get("shelters")
    if not isinstance(shelter_rows, list) \
            or not (1 <= len(shelter_rows) <= 10):
        raise ManualRecordError(
            "Pick between 1 and 10 shelters for this Signup.")
    shelters = []
    seen_shelters = set()
    for row in shelter_rows:
        if not isinstance(row, dict):
            raise ManualRecordError(
                "Each shelter must be {id, meals_needed}.")
        shelter = Shelter.objects.filter(
            pk=uuid_value(row.get("id"), "shelter"),
            program=program, is_active=True).first()
        if shelter is None:
            raise ManualRecordError(
                "Each shelter must be an active shelter in this "
                "program.")
        if shelter.id in seen_shelters:
            raise ManualRecordError(
                f"{shelter.name} was picked twice.")
        seen_shelters.add(shelter.id)
        if not can_coordinate_shelter(request.user, shelter):
            raise ManualRecordError(
                f"You are not an organizer for {shelter.name}.",
                status=403)
        meals = whole_number(
            row.get("meals_needed", shelter.meals_needed),
            "meals_needed", maximum=MAX_MEALS_NEEDED)
        shelters.append((shelter, meals))

    host, delivery, contributors = _resolve_team(program, data, request)
    if is_past and host is None:
        raise ManualRecordError(
            "Pick the host family who served, or leave this date "
            "unfilled. Past service is not recorded without a host.")
    for family in [f for f in (host, delivery) if f] + contributors:
        ensure_family_not_blocked(program, family)

    photo_ids = data.get("photo_ids") or []
    if not isinstance(photo_ids, list) or len(photo_ids) > 50:
        raise ManualRecordError(
            "photo_ids must be a list of at most 50.")
    photos = []
    for photo_id in photo_ids:
        photo = Photo.objects.filter(
            pk=uuid_value(photo_id, "photo")).first()
        if photo is None or not photo.consent_confirmed:
            raise ManualRecordError(
                "Each pic must already be uploaded with consent "
                "confirmed.")
        if photo.uploaded_by_id not in (None, request.user.id) \
                and photo.shift_id is None:
            raise ManualRecordError(
                "That pic belongs to another volunteer's upload.")
        photos.append(photo)

    notify = data.get("notify")
    if notify is None:
        notify = not is_past
    if not isinstance(notify, bool):
        raise ManualRecordError("notify must be true or false.")

    # Existing same-day Signups: reuse/group, never duplicate.
    shifts = []
    reused = False
    for shelter, meals in shelters:
        shift = Shift.objects.select_for_update() \
            .select_related("shelter", "shelter__program") \
            .filter(shelter=shelter, date=signup_date).first()
        if shift is not None:
            reused = True
            if shift.status == Shift.Status.CANCELLED:
                if is_past:
                    raise ManualRecordError(
                        f"{shelter.name} on {signup_date} was "
                        "cancelled. Reopen it from the Signup page "
                        "first, then record it.", status=409)
                if not services.reopen_cancelled_signup(shift):
                    raise ManualRecordError(
                        f"{shelter.name} on {signup_date} was "
                        "cancelled and cannot be reopened.",
                        status=409)
                shift.refresh_from_db()
            existing_host = services.slot_family(
                services.primary_of(shift), "cook")
            if host is not None and existing_host is not None \
                    and existing_host.id != host.id:
                raise ManualRecordError(
                    f"{shelter.name} on {signup_date} already has "
                    f"host {existing_host.name}. Resolve that "
                    "first; nothing was recorded.", status=409)
            existing_delivery = services.slot_family(
                services.primary_of(shift), "delivery")
            if delivery is not None and existing_delivery is not None \
                    and existing_delivery.id != delivery.id:
                raise ManualRecordError(
                    f"{shelter.name} on {signup_date} already has "
                    f"delivery {existing_delivery.name}. Resolve "
                    "that first; nothing was recorded.", status=409)
            if shift.meals_needed != meals \
                    and shift.status not in (
                        Shift.Status.READY_FOR_POST,
                        Shift.Status.COMPLETED):
                shift.meals_needed = meals
                shift.save(update_fields=["meals_needed", "updated_at"])
        else:
            shift = Shift.objects.create(
                shelter=shelter, date=signup_date, meals_needed=meals)
        shifts.append(shift)

    primaries = {services.primary_of(s).id for s in shifts}
    if len(primaries) > 1 and any(
            services.primary_of(s).linked_shifts.exists()
            or s.primary_shift_id for s in shifts):
        # Selected shelters already belong to different groups.
        grouped_ids = set()
        for shift in shifts:
            grouped_ids.update(
                g.id for g in services.grouped_shifts(
                    services.primary_of(shift)))
        if not {s.id for s in shifts} <= grouped_ids or len(primaries) > 1:
            raise ManualRecordError(
                "These shelters already belong to different grouped "
                "Signups that day. Record each group separately.",
                status=409)

    primary = services.primary_of(shifts[0])
    # Group selected shelters onto the primary.
    for shift in shifts:
        if shift.id == primary.id or shift.primary_shift_id == primary.id:
            continue
        if shift.primary_shift_id is not None:
            raise ManualRecordError(
                "These shelters already belong to different grouped "
                "Signups that day.", status=409)
        if services.accepted_offers(shift):
            raise ManualRecordError(
                f"{shift.shelter.name} already has a team that day. "
                "Record that Signup separately.", status=409)
        # Pending invites for a shelter joining a group are cancelled
        # (same rule as Add shelter); past ones expire silently.
        pending = list(shift.offers.select_related("family").filter(
            status=ShiftOffer.Status.OFFERED))
        for offer in pending:
            offer.status = ShiftOffer.Status.CANCELLED
            offer.responded_at = timezone.now()
            offer.decline_reason = services.RELINK_CANCEL_REASON
            offer.save(update_fields=[
                "status", "responded_at", "decline_reason",
                "updated_at"])
            if notify and not is_past:
                services.notify_family(
                    offer.family,
                    f"Update: your invite for {shift.shelter.name} "
                    f"on {shift.date:%b %d} was cancelled because "
                    f"{shift.shelter.name} was added to another "
                    "family's grouped Signup for the same date.",
                    program=program, reference_id=shift.id,
                    shift=shift, reference_type="shift_relinked")
        shift.primary_shift = primary
        shift.group_basis = "manual_add"
        shift.status = primary.status
        shift.save(update_fields=[
            "primary_shift", "group_basis", "status", "updated_at"])
        shift.photos.update(shift=primary)

    grouped = services.grouped_shifts(primary)
    # Only selected shelters get team mirrors; a wider existing
    # group keeps its team (host conflict already checked).
    selected_ids = {s.id for s in shifts}
    targets = [g for g in grouped if g.id in selected_ids] or [primary]

    def assign(family, role):
        if family is None:
            return
        for target in targets:
            existing = services.slot_family(target, "cook") \
                if role in ("cook", "cook_delivery") else \
                services.slot_family(target, "delivery") \
                if role == "delivery" else None
            if existing is not None and existing.id == family.id:
                continue
            if target.status in (Shift.Status.WAITING_FOR_PICS,
                                 Shift.Status.READY_FOR_POST,
                                 Shift.Status.COMPLETED):
                # Past record on a waiting Signup: add the missing
                # team row directly; _assign_family refuses past
                # the confirmed stage.
                ShiftOffer.objects.update_or_create(
                    shift=target, family=family, role=role,
                    defaults={
                        "status": ShiftOffer.Status.ACCEPTED,
                        "accepted_role": role,
                        "source": ShiftOffer.Source.ORGANIZER,
                        "invited_by": request.user,
                        "responded_at": timezone.now()})
            else:
                services._assign_family(
                    target, family, role, actor=request.user,
                    notify=bool(notify and target.id == primary.id),
                    source=ShiftOffer.Source.ORGANIZER)

    if host is not None and delivery is not None \
            and host.id == delivery.id:
        assign(host, ShiftOffer.Role.COOK_DELIVERY)
    else:
        assign(host, ShiftOffer.Role.COOK)
        assign(delivery, ShiftOffer.Role.DELIVERY)
    for family in contributors:
        assign(family, ShiftOffer.Role.CONTRIBUTOR)

    primary.refresh_from_db()
    services._sync_delivery_run(primary)
    services._sync_party(primary)
    services._refresh_group(primary)
    services._sync_shift_status(primary)

    menu_text = str(data.get("menu_text") or "").strip()[:255]
    note = str(data.get("note") or "").strip()[:2000]
    updates = []
    if menu_text and primary.host_meal != menu_text:
        primary.host_meal = menu_text
        updates.append("host_meal")
    if updates:
        primary.save(update_fields=[*updates, "updated_at"])
    # Audit line without any phone (notes are Ring 1/2 readable).
    audit = "Recorded manually by organizer."
    if note:
        audit = f"{audit} {note}"
    if audit not in (primary.notes or ""):
        services._append_note(primary, "manual-record", audit,
                              request.user)
        primary.save(update_fields=["notes", "updated_at"])

    for photo in photos:
        if photo.shift_id != primary.id:
            photo.shift = primary
            photo.save(update_fields=["shift", "updated_at"])

    credited = []
    if is_past:
        # Credit + hours now; pics decide Ready vs Pics needed.
        services.record_unconfirmed_delivery(
            primary, sum(g.meals_needed for g in grouped))
        credited = [str(f.id) for f in services.team_families(primary)]
        primary.refresh_from_db()
        if primary.photos.filter(consent_confirmed=True).exists() \
                and primary.status not in (
                    Shift.Status.READY_FOR_POST,
                    Shift.Status.COMPLETED):
            primary = services.complete_signup(
                primary, actor=request.user, source="organizer",
                today=today)
        elif primary.status in (Shift.Status.OPEN,
                                Shift.Status.OFFERED,
                                Shift.Status.ASSIGNED):
            primary.status = Shift.Status.WAITING_FOR_PICS
            primary.save(update_fields=["status", "updated_at"])
            services._propagate_status(primary)
    elif host is not None and notify:
        # Assignment notifications already sent per role above.
        pass

    primary.refresh_from_db()
    warnings = []
    if reused:
        warnings.append(
            "Existing Signup that day was reused, not duplicated.")
    duplicate_credits = ServiceRecord.objects.filter(
        shift__in=grouped).count()
    return {
        "shift_id": str(primary.id),
        "date": primary.date.isoformat(),
        "status": primary.status,
        "lifecycle_stage": primary.lifecycle_stage,
        "derived_status": primary.lifecycle_label,
        "reused_existing": reused,
        "warnings": warnings,
        "credited_family_ids": credited,
        "service_record_count": duplicate_credits,
        "total_meals": sum(g.meals_needed for g in grouped),
        "shelter_ids": [str(g.shelter_id) for g in grouped],
    }
