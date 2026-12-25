"""Supervisor services: CSV volunteer upload, roster, history, channel tests.

CSV upload is two-step and stateless: preview parses + classifies rows
without writing; confirm re-parses the same payload and writes, so a
stale preview can never create duplicates (dedupe re-checked at write).
Columns (header row, case-insensitive): name, phone, email (optional),
shelter / shelter_preference (optional, name or slug in this program),
family_name (optional; defaults to name), area/city (optional),
date_of_birth
(optional, supervisor-supplied and therefore UNVERIFIED until the
person claims and confirms them).

Duplicate phones (already in this program, in another family, or
repeated in the file) are never silently skipped/merged/duplicated:
confirm queues them in the DuplicatePhoneReview merge-review queue
and reports them as queued for a supervisor to resolve.
"""
import csv
import io
import re
from datetime import date as date_cls

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from apps.communications.optin import DEFAULT_ATTESTATION_BASIS, ensure_opt_in
from apps.core.utils import mask_phone, normalize_phone
from apps.families.models import Family, FamilyMember

from .models import (
    ChannelConfigAuditLog,
    DuplicatePhoneReview,
    ProgramChannelConfig,
    ProgramMembership,
)

MAX_CSV_ROWS = 1000
_BASIS_COLUMNS = ("whatsapp_opt_in_basis", "opt_in_basis",
                  "attestation_basis", "whatsapp_basis")


def parse_volunteer_rows(file_obj=None, rows=None):
    if rows is not None:
        raw = [dict(r) for r in rows]
    else:
        text = file_obj.read()
        if isinstance(text, bytes):
            text = text.decode("utf-8-sig")
        raw = list(csv.DictReader(io.StringIO(text)))
    out = []
    for row in raw:
        out.append({(k or "").strip().lower().replace(" ", "_"):
                    (str(v).strip() if v is not None else "")
                    for k, v in row.items() if k})
    return out[:MAX_CSV_ROWS]


def _shelter_for(program, value):
    if not value:
        return None
    from apps.shelters.models import Shelter

    qs = Shelter.objects.filter(program=program, is_active=True)
    return (qs.filter(name__iexact=value).first()
            or qs.filter(slug=value.lower()).first())


def _row_basis(row, default_basis=""):
    for column in _BASIS_COLUMNS:
        if (row.get(column) or "").strip():
            return row[column].strip()
    return (default_basis or "").strip()


def classify_volunteer_rows(program, rows, default_basis=""):
    """Preview classification; writes nothing.

    Duplicate-phone rows classify as ``duplicate_review``: confirm
    will queue them for supervisor merge review instead of creating,
    merging, or silently skipping them. ``whatsapp_opt_in_status``
    previews the opt-in each created row would get (attested when a
    basis is supplied per-row or as the confirm-level default,
    unknown otherwise).
    """
    seen_phones = set()
    results = []
    for i, row in enumerate(rows, start=1):
        name = row.get("name") or row.get("family_name") or ""
        family_name = row.get("family_name") or name
        phone = normalize_phone(row.get("phone") or "")
        email = row.get("email") or row.get("contact_email") or ""
        shelter_pref = (row.get("shelter") or row.get("shelter_preference")
                        or row.get("preferred_shelter") or "")
        basis = _row_basis(row, default_basis)
        entry = {"row": i, "name": name, "family_name": family_name,
                 "phone": phone, "email": email,
                 "shelter_preference": shelter_pref,
                 "whatsapp_opt_in_basis": basis,
                 "whatsapp_opt_in_status": "attested" if basis else "unknown"}
        errors = []
        if not name:
            errors.append("name is required")
        if len(re.sub(r"\D", "", phone)) < 10:
            errors.append("a valid phone is required")
        if email:
            try:
                validate_email(email)
            except ValidationError:
                errors.append("email is not valid")
        dob_raw = (row.get("date_of_birth") or row.get("dob") or "").strip()
        if dob_raw:
            try:
                date_cls.fromisoformat(dob_raw)
            except ValueError:
                errors.append("date_of_birth must be YYYY-MM-DD")
        shelter = _shelter_for(program, shelter_pref) if shelter_pref else None
        if shelter_pref and shelter is None:
            errors.append(f"unknown shelter '{shelter_pref}' in this program")
        entry["shelter_id"] = str(shelter.id) if shelter else None
        if errors:
            entry.update(status="error", errors=errors)
            results.append(entry)
            continue
        member = FamilyMember.objects.filter(phone=phone).select_related(
            "family").order_by("created_at").first()
        if phone in seen_phones:
            entry.update(
                status="duplicate_review",
                duplicate_reason=DuplicatePhoneReview.Reason.DUPLICATE_IN_FILE,
                family_id=str(member.family_id) if member else None,
                errors=["duplicate phone earlier in this file; "
                        "will be queued for merge review"])
        elif member is not None and ProgramMembership.objects.filter(
                program=program, family=member.family,
                status=ProgramMembership.Status.ACTIVE).exists():
            entry.update(
                status="duplicate_review",
                duplicate_reason=DuplicatePhoneReview.Reason.ALREADY_IN_PROGRAM,
                family_id=str(member.family_id),
                errors=["phone already a volunteer in this program; "
                        "will be queued for merge review"])
        elif member is not None:
            entry.update(
                status="duplicate_review",
                duplicate_reason=DuplicatePhoneReview.Reason.OTHER_FAMILY,
                family_id=str(member.family_id),
                errors=["phone belongs to another family; "
                        "will be queued for merge review"])
        else:
            entry.update(status="create", errors=[])
        seen_phones.add(phone)
        results.append(entry)
    summary = {"total": len(results),
               "create": sum(r["status"] == "create" for r in results),
               "duplicate_review": sum(
                   r["status"] == "duplicate_review" for r in results),
               "error": sum(r["status"] == "error" for r in results)}
    return {"summary": summary, "rows": results,
            # Easy/default attestation for existing-volunteer uploads:
            # the client pre-fills this (supervisor may edit it) and
            # sends it back as the confirm-level basis.
            "suggested_whatsapp_opt_in_basis": DEFAULT_ATTESTATION_BASIS}


def _apply_shelter_and_membership(program, family, shelter, actor,
                                  joined_via="supervisor_csv"):
    if shelter is not None:
        from apps.shelters.models import ShelterVolunteer

        ShelterVolunteer.objects.update_or_create(
            shelter=shelter, family=family,
            defaults={"is_active": True, "eligible": True,
                      "source": ShelterVolunteer.Source.IMPORT,
                      "added_by": actor})
        if family.preferred_shelter_id is None:
            family.preferred_shelter = shelter
            family.save(update_fields=["preferred_shelter", "updated_at"])
    ProgramMembership.objects.update_or_create(
        program=program, family=family,
        defaults={"status": ProgramMembership.Status.ACTIVE,
                  "joined_via": joined_via, "added_by": actor})


def _record_upload_opt_in(program, family, basis, actor,
                          source="supervisor_csv", defer_welcome=False):
    """Attested when a basis was supplied, unknown without one.
    Never overrides an existing opt-out (ensure_opt_in guards)."""
    from apps.communications.models import WhatsAppOptIn

    if basis:
        record, applied = ensure_opt_in(
            program, family, status=WhatsAppOptIn.Status.ATTESTED,
            basis=basis, source=source, recorded_by=actor)
    else:
        record, applied = ensure_opt_in(
            program, family, status=None, source=source,
            recorded_by=actor)
    # Each added volunteer receives the welcome message (approved
    # list, signup messages, YES/MANUAL/LEAVE/STOP), staged in
    # trial batches to protect the WhatsApp account: first batch
    # sends, the rest queue for supervisor review. Policy-checked,
    # so unknown/opted-out volunteers get a blocked log, not a send.
    from apps.communications.batches import enqueue_welcome

    enqueue_welcome(program, family, actor=actor,
                    defer_trial=defer_welcome)
    return record, applied


def _queue_duplicate(program, entry, row, actor):
    member = FamilyMember.objects.filter(phone=entry["phone"]) \
        .select_related("family").order_by("created_at").first()
    shelter = _shelter_for(program, entry["shelter_preference"]) \
        if entry["shelter_preference"] else None
    review, created = DuplicatePhoneReview.objects.get_or_create(
        program=program, phone=entry["phone"],
        incoming_name=entry["name"],
        status=DuplicatePhoneReview.Status.OPEN,
        defaults={
            "reason": entry.get("duplicate_reason")
            or DuplicatePhoneReview.Reason.OTHER_FAMILY,
            "incoming_family_name": entry["family_name"],
            "incoming_email": entry["email"],
            "incoming_shelter": shelter,
            "opt_in_basis": entry["whatsapp_opt_in_basis"],
            "row_data": {k: v for k, v in row.items()},
            "existing_family": member.family if member else None,
            "existing_member": member,
            "uploaded_by": actor,
        })
    if not created and member is not None and review.existing_family_id is None:
        review.existing_family = member.family
        review.existing_member = member
        review.save(update_fields=["existing_family", "existing_member",
                                   "updated_at"])
    return review


@transaction.atomic
def confirm_volunteer_rows(program, rows, actor, default_basis=""):
    """Create phone-only family/member/membership for new rows;
    queue duplicate phones for merge review. ``default_basis`` is
    the supervisor's attestation covering rows without their own
    basis column (recorded with the supervisor as attester)."""
    preview = classify_volunteer_rows(program, rows,
                                      default_basis=default_basis)
    created, queued, errors = [], [], []
    for entry, row in zip(preview["rows"], rows, strict=True):
        if entry["status"] == "error":
            errors.append(entry)
            continue
        if entry["status"] == "duplicate_review":
            review = _queue_duplicate(program, entry, row, actor)
            queued.append({**entry, "status": "queued_for_review",
                           "duplicate_review_id": str(review.id),
                           "existing_family_id":
                           str(review.existing_family_id)
                           if review.existing_family_id else None})
            continue
        shelter = _shelter_for(program, entry["shelter_preference"]) \
            if entry["shelter_preference"] else None
        # Phone-only volunteer: NO login account is created. They
        # receive shifts/reminders/action links by WhatsApp; if
        # this phone later signs up via OTP, the record is claimed
        # (linked) with history/memberships preserved.
        family = Family.objects.create(
            name=entry["family_name"], created_by=None,
            contact_email=entry["email"],
            city=row.get("city", ""), area=row.get("area", ""),
            preferred_shelter=shelter)
        dob_raw = (row.get("date_of_birth") or row.get("dob") or "").strip()
        FamilyMember.objects.create(
            family=family, user=None, name=entry["name"],
            relationship=FamilyMember.Relationship.SELF,
            phone=entry["phone"], is_primary=True,
            # Supervisor-supplied profile details: unverified until
            # the person claims and confirms them.
            date_of_birth=date_cls.fromisoformat(dob_raw) if dob_raw else None,
            profile_details_source="supervisor_csv")
        _apply_shelter_and_membership(program, family, shelter, actor)
        record, _ = _record_upload_opt_in(
            program, family, entry["whatsapp_opt_in_basis"], actor,
            defer_welcome=True)
        created.append({**entry, "family_id": str(family.id),
                        "status": "created",
                        "whatsapp_opt_in_status":
                        record.status if record else "unknown"})
    # All rows queued: send only the trial batch, then pause for
    # supervisor review of replies/opt-outs before the rest.
    from apps.communications.batches import batch_payload, start_trial_batch

    batch = start_trial_batch(program, actor=actor)
    return {"summary": {"total": len(rows), "created": len(created),
                        "queued": len(queued), "errors": len(errors)},
            "created": created, "queued": queued, "errors": errors,
            "whatsapp_send_batch": batch_payload(batch) if batch else None}


@transaction.atomic
def resolve_duplicate_review(review, action, actor, note=""):
    """Resolve one merge-review item. Merging preserves the existing
    family's memberships/history and never deletes anything; creating
    separate keeps both families (claiming that phone later will be
    flagged ambiguous rather than silently merged)."""
    if review.status != DuplicatePhoneReview.Status.OPEN:
        raise ValueError("This duplicate review was already resolved.")
    if action not in DuplicatePhoneReview.Resolution.values:
        raise ValueError(
            f"action must be one of {DuplicatePhoneReview.Resolution.values}")
    program = review.program
    resolved_family = None
    if action == DuplicatePhoneReview.Resolution.MERGE_INTO_EXISTING:
        family = review.existing_family
        if family is None:
            member = FamilyMember.objects.filter(phone=review.phone) \
                .select_related("family").order_by("created_at").first()
            family = member.family if member else None
        if family is None:
            raise ValueError("The existing family no longer exists; "
                             "create separate or discard instead.")
        if review.incoming_email and not family.contact_email:
            family.contact_email = review.incoming_email
            family.save(update_fields=["contact_email", "updated_at"])
        _apply_shelter_and_membership(program, family,
                                      review.incoming_shelter, actor)
        _record_upload_opt_in(program, family, review.opt_in_basis, actor,
                              source="supervisor_csv")
        resolved_family = family
        review.status = DuplicatePhoneReview.Status.RESOLVED
    elif action == DuplicatePhoneReview.Resolution.CREATE_SEPARATE:
        # One number = one family: a separate family with the same
        # number can no longer be created. Merge or discard instead.
        raise ValueError(
            "That number already belongs to a family. "
            "Merge into that family or discard this row.")
    else:  # discard
        review.status = DuplicatePhoneReview.Status.DISCARDED
    review.resolution_action = action
    review.resolved_family = resolved_family
    review.resolved_by = actor
    review.resolved_at = timezone.now()
    review.resolution_note = (note or "")[:2000]
    review.save()
    return review


def past_cook_photos_by_family(program, family_ids, limit=8):
    """{family_id: [{url, date, caption}]} consent-confirmed past
    cooking pics, newest first, capped per family. Party-host and
    accepted-cook Signup photos in this program only. Families
    with none map to [] (UI shows nothing)."""
    from django.db.models import Q

    from apps.shifts.models import Photo

    family_ids = list(family_ids)
    out = {fid: [] for fid in family_ids}
    if not family_ids or program is None:
        return out
    photos = (Photo.objects.filter(consent_confirmed=True)
              .filter(Q(party__host_family_id__in=family_ids,
                        party__program=program)
                      | Q(shift__shelter__program=program,
                          shift__offers__family_id__in=family_ids,
                          shift__offers__status__in=(
                              "accepted", "completed")))
              .select_related("party", "shift")
              .prefetch_related("shift__offers")
              .order_by("-created_at").distinct())
    seen = set()
    for photo in photos:
        from apps.core.utils import photo_public_url
        url = photo_public_url(photo)
        if not url or photo.id in seen:
            continue
        seen.add(photo.id)
        owners = set()
        if photo.party_id and photo.party.host_family_id in out:
            owners.add(photo.party.host_family_id)
        if photo.shift_id:
            for offer in photo.shift.offers.all():
                if offer.family_id in out and offer.status in (
                        "accepted", "completed"):
                    owners.add(offer.family_id)
        when = (photo.party.date if photo.party_id else
                photo.shift.date if photo.shift_id else
                photo.created_at.date())
        for fid in owners:
            if len(out[fid]) < limit:
                out[fid].append({
                    "url": url,
                    "date": when.isoformat() if when else None,
                    "caption": photo.caption or "",
                })
    return out


def supervisor_family_payload(family, program):
    """Privacy-safe supervisor view: contact fields needed to manage
    the volunteer list; never DOB, home address, minors."""
    primary = family.members.filter(is_primary=True).first() \
        or family.members.order_by("created_at").first()
    membership = family.program_memberships.filter(program=program).first()
    from apps.communications.optin import opt_in_payload
    from apps.shifts.fairness import fairness_for_family
    from apps.shifts.services import auto_scheduling_payload

    auto = auto_scheduling_payload(program, family)

    # Organizer status per member (supervisor grant in this
    # program), so the volunteer detail can offer promote/demote.
    # Only organizers ever receive this payload.
    from .models import ProgramSupervisor

    organizer_user_ids = set(ProgramSupervisor.objects.filter(
        program=program, is_active=True).values_list("user_id", flat=True))
    organizer_phones = set(ProgramSupervisor.objects.filter(
        program=program, is_active=True)
        .values_list("user__phone", flat=True))

    # Distance vs the family's preferred shelter when one is set
    # (and in this program); the assign pool endpoint takes an
    # explicit ?shelter= for the Signup being assigned.
    preferred = family.preferred_shelter
    if preferred is not None and preferred.program_id != program.id:
        preferred = None

    return {
        "family_id": str(family.id), "name": family.name,
        "city": family.city, "area": family.area,
        "contact_email": family.contact_email,
        "preferred_shelter_id": str(family.preferred_shelter_id)
        if family.preferred_shelter_id else None,
        "primary_name": primary.name if primary else "",
        "primary_phone": primary.phone if primary else "",
        "member_count": family.members.count(),
        # Organizer family-members section: names, phones and
        # relationships needed to manage the family. Never DOB.
        "members": [{
            "id": str(m.id), "name": m.name,
            "relationship": m.relationship, "phone": m.phone,
            "phone_verified": m.phone_verified,
            "is_primary": m.is_primary, "is_minor": m.is_minor,
            "is_minor_override": m.is_minor_override,
            "has_login": m.user_id is not None,
            "is_organizer": bool(
                (m.user_id and m.user_id in organizer_user_ids)
                or (m.phone and normalize_phone(m.phone)
                    in organizer_phones)),
            "profile_details_source": m.profile_details_source,
        } for m in family.members.all().order_by(
            "-is_primary", "name")],
        "membership_status": membership.status if membership else None,
        "joined_via": membership.joined_via if membership else None,
        "is_active": family.is_active,
        # WhatsApp opt-in status/basis/attester: opted-out and
        # unknown volunteers receive no shift messages (see optin.py).
        "whatsapp_opt_in": opt_in_payload(program, family),
        # Auto-scheduling mode/main shelter/offered Signup/one-week
        # eligibility, flat aliases plus the nested shape.
        "auto_scheduling": auto,
        "main_shelter_id": auto["main_shelter_id"],
        "main_shelter_name": auto["main_shelter_name"],
        "main_shelter": auto["main_shelter"],
        "offered_sunday": auto["offered_sunday"],
        "next_offered_sunday": auto["next_offered_sunday"],
        "last_successful_cooking_party_date":
            auto["last_successful_cooking_party_date"],
        "auto_scheduling_eligible_from":
            auto["auto_scheduling_eligible_from"],
        "eligible_from": auto["eligible_from"],
        "shelter_mappings": [{
            "id": str(m.id),
            "shelter_id": str(m.shelter_id),
            "shelter_name": m.shelter.name,
            "shelter_slug": m.shelter.slug,
            "eligible": m.eligible,
            "preferred": m.preferred,
            "is_main_shelter":
                str(m.shelter_id) == auto["main_shelter_id"],
            "is_main": str(m.shelter_id) == auto["main_shelter_id"],
            "is_active": m.is_active,
            "source": m.source,
        } for m in family.shelter_mappings.select_related("shelter")
            if m.shelter.program_id == program.id],
        "fairness": fairness_for_family(family, shelter=preferred),
        "past_cook_photos": past_cook_photos_by_family(
            program, [family.id], limit=20)[family.id],
    }


def family_history_blockers(family, program):
    """Reasons a hard delete is unsafe (history would be destroyed)."""
    blockers = []
    if family.service_records.exists():
        blockers.append("has service history")
    if family.shift_offers.filter(status__in=["accepted", "completed"]).exists():
        blockers.append("has accepted/completed shifts")
    if family.hosted_parties.exists():
        blockers.append("has hosted cooking parties")
    if family.delivery_runs.exists():
        blockers.append("has delivery runs")
    if family.program_memberships.filter(
            status=ProgramMembership.Status.ACTIVE).exclude(
            program=program).exists():
        blockers.append("is an active member of another program")
    user_ids = [m.user_id for m in family.members.all() if m.user_id]
    if user_ids:
        from apps.programs.models import ProgramSupervisor
        from apps.shelters.models import CoordinatorAssignment

        if ProgramSupervisor.objects.filter(
                user_id__in=user_ids, is_active=True).exists():
            blockers.append("a member supervises a program")
        if CoordinatorAssignment.objects.filter(
                user_id__in=user_ids, is_active=True).exists():
            blockers.append("a member coordinates a shelter")
    return blockers


def program_roster(program, date_from=None, date_to=None, shelter_id=None,
                   status=None):
    """All shifts in the program with cook/delivery assignment."""
    from apps.shifts.models import Shift
    from apps.shifts.serializers import ShiftSerializer

    qs = Shift.objects.filter(
        shelter__program=program, primary_shift__isnull=True
    ).select_related("shelter").prefetch_related(
        "offers__family", "parties", "linked_shifts__shelter")
    if date_from:
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)
    if shelter_id:
        from django.db.models import Q

        qs = qs.filter(Q(shelter_id=shelter_id)
                       | Q(linked_shifts__shelter_id=shelter_id)).distinct()
    if status:
        qs = qs.filter(status=status)
    rows = []
    for shift in qs.order_by("date", "shelter__name")[:500]:
        data = ShiftSerializer(shift).data
        run = getattr(shift, "delivery_run", None)
        rows.append({
            "shift_id": data["id"], "date": data["date"],
            "start_time": data["start_time"], "status": data["status"],
            "meals_needed": data["meals_needed"],
            "total_meals": data["total_meals"],
            "linked_shifts": data["linked_shifts"],
            "shelter": {"id": str(shift.shelter_id), "name": shift.shelter.name},
            "cook_family": data["cook_family"],
            "delivery_family": data["delivery_family"],
            "party_id": data["party_id"],
            "delivery_run_status": run.status if run else None,
        })
    return rows


def volunteer_history(program, family):
    """Past + future shifts/offers/service for one family in a program."""
    from django.utils import timezone

    from apps.shifts.models import ServiceRecord, ShiftOffer
    from apps.shifts.serializers import ServiceRecordSerializer, ShiftOfferSerializer

    today = timezone.localdate()
    offers = ShiftOffer.objects.filter(
        family=family, shift__shelter__program=program).select_related(
        "shift", "shift__shelter", "family").order_by("-shift__date")
    records = ServiceRecord.objects.filter(
        family=family, shelter__program=program).select_related("family")
    upcoming = [o for o in offers if o.shift.date >= today
                and o.status in ("offered", "accepted")]
    past = [o for o in offers if o.shift.date < today
            or o.status in ("completed", "declined", "cancelled", "expired")]
    return {
        "family": supervisor_family_payload(family, program),
        "upcoming_shifts": ShiftOfferSerializer(upcoming, many=True).data,
        "past_shifts": ShiftOfferSerializer(past, many=True).data,
        "offers": ShiftOfferSerializer(list(offers), many=True).data,
        "service_records": ServiceRecordSerializer(records, many=True).data,
        "counts": {"upcoming": len(upcoming), "past": len(past),
                   "service_records": records.count(),
                   "meals_served": sum(r.meals_served for r in records)},
    }


# --- Channel tests -----------------------------------------------------
# Triple safety, same as live posting: channel enabled + posting_mode
# live + credentials. Dry-run/console simulates with NO network call.
# A live Facebook/Instagram test is a public post, so it additionally
# requires explicit confirm=true. WhatsApp tests go only to the
# supervisor's own phone.

def _audit_test(program, actor, channel, status):
    ChannelConfigAuditLog.objects.create(
        program=program, changed_by=actor,
        changed_fields=[f"channel_test:{channel}:{status}"])


def test_channel(program, channel, actor, confirm=False):
    config, _ = ProgramChannelConfig.objects.get_or_create(program=program)
    if channel == "whatsapp":
        result = _test_whatsapp(program, config, actor)
    else:
        result = _test_social(program, config, channel, confirm)
    _audit_test(program, actor, channel, result["status"])
    result.update(channel=channel, program_slug=program.slug,
                  posting_mode=config.posting_mode)
    return result


def _test_whatsapp(program, config, actor):
    from apps.communications.models import NotificationLog
    from apps.communications.providers import (
        button_payload,
        first_name,
        send_whatsapp,
    )
    from apps.communications.resolution import resolve_whatsapp

    to = actor.phone
    base = {"to": mask_phone(to)}
    if not config.whatsapp_enabled and not (
            settings.WHATSAPP_PROVIDER == "cloud"
            and settings.WHATSAPP_ACCESS_TOKEN):
        return {**base, "mode": "disabled", "status": "skipped_disabled",
                "detail": "WhatsApp is not enabled for this program. "
                          "Enable it in channel settings, then test again."}
    if config.posting_mode != ProgramChannelConfig.PostingMode.LIVE:
        log = NotificationLog.objects.create(
            user=actor, program=program, phone=to, template="channel_test",
            body=f"Test message from {program.name} (dry run, not sent).",
            status=NotificationLog.Status.DEV,
            reference_type="channel_test")
        return {**base, "mode": "dry_run", "status": "simulated",
                "log_id": str(log.id),
                "detail": "Dry run: simulated successfully, nothing sent. "
                          "Set posting mode to live to send a real test "
                          "to your own phone."}
    resolved = resolve_whatsapp(program)
    if resolved.source == "console":
        return {**base, "mode": "console", "status": "simulated",
                "detail": "Console provider: simulated, nothing sent."}
    log = send_whatsapp(
        to, body=f"Test message from {program.name}. Your WhatsApp "
                 f"channel is working.",
        payload={"template_params": [first_name(
                     getattr(actor, "name", "") or program.name)],
                 "button_payloads": [
                     button_payload("intro", a, program.id)
                     for a in ("yes", "manual", "leave")]},
        user=actor, reference_type="channel_test", program=program,
        template_kind="intro")
    ok = log.status == NotificationLog.Status.SENT
    return {**base, "mode": "live",
            "status": "sent" if ok else "failed",
            "log_id": str(log.id),
            "provider_message_id": log.provider_message_id,
            "detail": "Test sent to your own phone." if ok
                      else (log.error or "Provider send failed.")}


def _test_social(program, config, channel, confirm):
    from apps.communications.resolution import resolve_social
    from apps.communications.social import get_social_provider

    enabled = config.facebook_enabled if channel == "facebook" \
        else config.instagram_enabled
    resolved = resolve_social(channel, program)
    if not enabled and resolved.source == "disabled":
        return {"mode": "disabled", "status": "skipped_disabled",
                "detail": f"{channel.title()} is not enabled for this "
                          f"program. Enable it in channel settings first."}
    if not resolved.live:
        return {"mode": "dry_run", "status": "simulated",
                "detail": "Dry run: simulated successfully, nothing "
                          "posted. Set posting mode to live (and confirm) "
                          "for a real test post."}
    if not confirm:
        return {"mode": "live", "status": "requires_confirmation",
                "detail": "Live mode: a test would publish a public post. "
                          "Re-send with confirm=true to proceed."}
    provider = get_social_provider(channel, program=program)
    if provider is None:
        return {"mode": "disabled", "status": "skipped_disabled",
                "detail": f"{channel.title()} provider is disabled."}
    result = provider.post(
        f"Test post from {program.name} — channel check, please ignore. "
        f"Join us: {program.signup_url()}",
        image_url=program.logo_url or None, link=program.signup_url())
    return {"mode": "live", "status": result.status,
            "external_id": result.external_id, "error": result.error,
            "detail": "Test post published." if result.status == "posted"
                      else (result.error or f"Provider returned {result.status}.")}


def my_history(family, program_slug=None):
    """A volunteer's own full history across every program they belong
    to (claimed phone-only history included): past/future shifts,
    offers, service records and award standing, grouped per program.

    Programs come from memberships (any status, so history survives a
    removal) unioned with programs where shift/service history exists.
    A user with no family (supervisor/coordinator only) gets an empty
    history, not an error.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.recognition.services import award_rankings
    from apps.shifts.models import ServiceRecord, ShiftOffer
    from apps.shifts.serializers import ServiceRecordSerializer, ShiftOfferSerializer

    from .models import Program

    empty_counts = {"upcoming": 0, "past": 0, "offers": 0,
                    "service_records": 0, "meals_served": 0,
                    "services_last_12m": 0}
    if family is None:
        return {"family_id": None, "programs": [], "totals": dict(empty_counts)}
    memberships = {m.program_id: m for m in family.program_memberships
                   .select_related("program")}
    program_ids = set(memberships)
    program_ids |= set(ShiftOffer.objects.filter(family=family)
                       .values_list("shift__shelter__program_id", flat=True))
    program_ids |= set(ServiceRecord.objects.filter(
        family=family, shelter__isnull=False)
        .values_list("shelter__program_id", flat=True))
    programs = Program.objects.filter(pk__in=program_ids).order_by("name")
    if program_slug:
        programs = programs.filter(slug=program_slug)
    today = timezone.localdate()
    since = today - timedelta(days=365)
    totals = dict(empty_counts)
    entries = []
    for program in programs:
        offers = list(ShiftOffer.objects.filter(
            family=family, shift__shelter__program=program).select_related(
            "shift", "shift__shelter", "family").order_by("-shift__date"))
        records = list(ServiceRecord.objects.filter(
            family=family, shelter__program=program).select_related("family")
            .order_by("-service_date"))
        upcoming = [o for o in offers if o.shift.date >= today
                    and o.status in ("offered", "accepted")]
        past = [o for o in offers if o.shift.date < today
                or o.status in ("completed", "declined", "cancelled", "expired")]
        counts = {
            "upcoming": len(upcoming), "past": len(past),
            "offers": len(offers), "service_records": len(records),
            "meals_served": sum(r.meals_served for r in records),
            "services_last_12m": sum(
                1 for r in records
                if r.verified and since <= r.service_date <= today),
        }
        for key in totals:
            totals[key] += counts[key]
        # Own award standing in this program (rolling 12 months);
        # null until the family has verified service there.
        award = next((row for row in award_rankings(program=program)
                      if row["family_id"] == str(family.id)), None)
        membership = memberships.get(program.id)
        entries.append({
            "program": {"id": str(program.id), "slug": program.slug,
                        "name": program.name, "brand_name": program.brand_name},
            "membership_status": membership.status if membership else None,
            "joined_via": membership.joined_via if membership else None,
            "upcoming_shifts": ShiftOfferSerializer(upcoming, many=True).data,
            "past_shifts": ShiftOfferSerializer(past, many=True).data,
            "offers": ShiftOfferSerializer(offers, many=True).data,
            "service_records": ServiceRecordSerializer(records, many=True).data,
            "award": award,
            "counts": counts,
        })
    return {"family_id": str(family.id), "family_name": family.name,
            "programs": entries, "totals": totals}
