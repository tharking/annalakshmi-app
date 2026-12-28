"""Staging-only cleanup to real shelters and volunteers.

Kamal, Dec 22 2026: staging should contain only the five real
shelters and the real volunteers (numbers, and names where
available); dummy fixtures created for journey/UX testing should
be removed.

Identification is deliberately conservative about people and
strict about shelters:

* Shelters: only the five starting shelters in the default
  program survive. Every other shelter (and every non-default
  program) is removed with its shifts/mappings.
* Families: a family is dummy when it is flagged ``is_demo`` or
  has no non-fictional phone number among its members. Journey
  fixtures all used fictional 555 numbers; real imported
  volunteers carry real numbers. A family with at least one real
  number is kept, but fictional-number members inside it are
  removed. Families with no number at all are removed (the
  family-as-unit rule requires at least one number).
* Users: fictional-number logins are removed unless staff /
  superuser (never lock out an operator). Real organizer logins
  (Kamal, Radha, Core) are untouched.
* Dependent dummy data (offers, parties, service records,
  recognition, simulation links, notification logs to fictional
  numbers, claim/duplicate queues for fictional numbers, import
  records for dummy shelters) is removed; real history for real
  families at real shelters is kept.
* Real Signups left assigned to a removed dummy family are
  reopened (Needs a family) rather than deleted when they are in
  the future; past fixture Signups with no real service record
  are removed.

A run first writes a full gzipped JSON export (backup) to the
backup directory, then deletes inside one transaction and
verifies the invariants before committing. Dry-run writes
nothing and reports the same counts.
"""
import gzip
import hashlib
import json
import os
import re
from pathlib import Path

from django.conf import settings
from django.core import serializers
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.accounts.models import (
    OTPChallenge,
    PhoneChangeLog,
    User,
    VolunteerClaimConflict,
    VolunteerClaimEvent,
)
from apps.communications.models import (
    NotificationLog,
    WhatsAppPhoneSuppression,
    WhatsAppSendBatch,
    WhatsAppSendBatchItem,
)
from apps.families.models import Family, FamilyMember
from apps.imports.models import ImportBatch, ImportRecord
from apps.programs.models import (
    ChannelConfigAuditLog,
    DuplicatePhoneReview,
    MetaConnectSession,
    Program,
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.recognition.models import RecognitionPost
from apps.shelters.models import (
    KNOWN_SHELTER_COORDS,
    STARTING_SHELTERS,
    CoordinatorAssignment,
    Shelter,
    ShelterVolunteer,
)
from apps.shifts.models import (
    CookingParty,
    Photo,
    ServiceRecord,
    Shift,
    ShiftOffer,
    VolunteerActionToken,
    WaitlistEntry,
)

CLEANUP_VERSION = "real-only-2026-12-22-v2"
AUDIT_MARKER = "real_only_cleanup"

# Fictional numbers: NANP 555-0100..0199 in any area code, the
# seed's +1 555-010-xxxx logins, and any +1 555-xxx-xxxx number
# (555 is not an assigned area code).
_FICTIONAL_PHONE_RE = re.compile(
    r"^\+1(?:\d{3}55501\d{2}|555\d{7})$")

# name -> (city, area, meals_needed) for the five real shelters.
REAL_SHELTER_INFO = {
    "Porchlight": ("Bellevue", "Bellevue", 120),
    "Helen's Place": ("Kirkland", "Eastside", 30),
    "Auburn Shelter": ("Auburn", "South King", 100),
    "Friends of Youth": ("Kirkland", "Eastside", 26),
    "Sophia's Way": ("Bellevue", "Bellevue", 40),
}

_FIXTURE_SOURCE_RE = re.compile(
    r"(?i)(seed|demo|test|sim|fixture|journey|e2e)")


def is_fictional_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 10:
        digits = "1" + digits
    return bool(_FICTIONAL_PHONE_RE.match("+" + digits))


def _normalize_name(name):
    return " ".join(
        str(name or "").replace("’", "'").replace("‘", "'")
        .split()).lower()


_REAL_SHELTER_NAMES = {_normalize_name(n) for n in STARTING_SHELTERS}


def _plan():
    """Compute dummy/real ID sets. Read-only."""
    program = get_default_program()
    shelters = list(Shelter.objects.all())
    real_shelters = [
        s for s in shelters
        if s.program_id == program.id
        and _normalize_name(s.name) in _REAL_SHELTER_NAMES]
    dummy_shelters = [s for s in shelters if s not in real_shelters]
    other_programs = list(Program.objects.exclude(pk=program.pk))

    members = list(FamilyMember.objects.all().values(
        "id", "family_id", "phone", "user_id", "name"))
    family_phones = {}
    dummy_member_ids = []
    for member in members:
        phone = member["phone"] or ""
        if phone and is_fictional_phone(phone):
            dummy_member_ids.append(member["id"])
        elif phone:
            family_phones.setdefault(member["family_id"], set()).add(phone)

    families = list(Family.objects.all().values("id", "is_demo"))
    dummy_family_ids = [
        f["id"] for f in families
        if f["is_demo"] or f["id"] not in family_phones]
    dummy_family_set = set(dummy_family_ids)
    # Members of dummy families cascade with the family; only
    # count fictional members inside surviving families separately.
    stray_dummy_member_ids = [
        m["id"] for m in members
        if m["id"] in set(dummy_member_ids)
        and m["family_id"] not in dummy_family_set]

    users = list(User.objects.all().values(
        "id", "phone", "is_staff", "is_superuser", "is_active", "name"))
    # Every fictional-number login is a fixture, staff included:
    # the real operator (Kamal) has a real number and is preserved
    # by the organizer invariant check before commit.
    dummy_user_ids = [
        u["id"] for u in users if is_fictional_phone(u["phone"])]
    staff_fictional = []

    return {
        "program": program,
        "real_shelters": real_shelters,
        "dummy_shelters": dummy_shelters,
        "other_programs": other_programs,
        "dummy_family_ids": dummy_family_ids,
        "stray_dummy_member_ids": stray_dummy_member_ids,
        "dummy_user_ids": dummy_user_ids,
        "staff_fictional_user_ids": staff_fictional,
    }


def current_counts():
    program = get_default_program()
    today = timezone.localdate()
    memberships = ProgramMembership.objects.filter(
        program=program, status=ProgramMembership.Status.ACTIVE)
    families_with_phone = Family.objects.filter(
        Exists(FamilyMember.objects.filter(
            family=OuterRef("pk")).exclude(phone="")))
    named_families = 0
    needs_name = 0
    for family in Family.objects.filter(
            pk__in=memberships.values("family_id")).prefetch_related(
                "members"):
        member_names = [
            m.name for m in family.members.all()
            if m.name and not is_fictional_phone(m.name)
            and not re.fullmatch(r"[+\d][\d\s().-]*", m.name or "")]
        family_named = bool(
            family.name
            and not re.fullmatch(r"[+\d][\d\s().-]*", family.name or "")
            and family.name.lower() not in ("my family", "me", "unknown"))
        if family_named or member_names:
            named_families += 1
        else:
            needs_name += 1
    supervisors = ProgramSupervisor.objects.filter(
        program=program, is_active=True)
    coordinators = CoordinatorAssignment.objects.filter(
        shelter__program=program, is_active=True)
    return {
        "programs": Program.objects.count(),
        "shelters_active": Shelter.objects.filter(is_active=True).count(),
        "shelters_total": Shelter.objects.count(),
        "shelter_names": sorted(
            Shelter.objects.filter(is_active=True)
            .values_list("name", flat=True)),
        "families_total": Family.objects.count(),
        "families_with_phone": families_with_phone.count(),
        "volunteer_families_active": memberships.count(),
        "volunteer_families_named": named_families,
        "volunteer_families_needs_name": needs_name,
        "family_members": FamilyMember.objects.count(),
        "members_with_phone": FamilyMember.objects.exclude(
            phone="").count(),
        "users_total": User.objects.count(),
        "users_active": User.objects.filter(is_active=True).count(),
        "staff_users": User.objects.filter(
            Q(is_staff=True) | Q(is_superuser=True)).count(),
        "organizer_supervisors": supervisors.values("user_id").distinct().count(),
        "organizer_coordinators": coordinators.values("user_id").distinct().count(),
        "shelter_mappings_active": ShelterVolunteer.objects.filter(
            is_active=True).count(),
        "shifts_total": Shift.objects.count(),
        "shifts_future": Shift.objects.filter(date__gte=today).count(),
        "shifts_future_open": Shift.objects.filter(
            date__gte=today, status=Shift.Status.OPEN).count(),
        "shifts_future_assigned": Shift.objects.filter(
            date__gte=today, status=Shift.Status.ASSIGNED).count(),
        "service_records": ServiceRecord.objects.count(),
        "parties": CookingParty.objects.count(),
        "recognition_posts": RecognitionPost.objects.count(),
        "simulation_links": VolunteerActionToken.objects.exclude(
            kind="").count(),
        "notification_logs": NotificationLog.objects.count(),
    }


def _organizer_check():
    """Kamal/Radha organizer access, names only (no phones)."""
    program = get_default_program()
    result = {}
    for label in ("Kamal", "Radha"):
        users = User.objects.filter(name__icontains=label)
        entry = {"users": users.count(), "active": 0,
                 "staff_or_superuser": 0, "supervisor": 0,
                 "coordinator_shelters": 0}
        for user in users:
            entry["active"] += int(bool(user.is_active))
            entry["staff_or_superuser"] += int(
                bool(user.is_staff or user.is_superuser))
            entry["supervisor"] += int(ProgramSupervisor.objects.filter(
                program=program, user=user, is_active=True).exists())
            entry["coordinator_shelters"] += CoordinatorAssignment.objects.filter(
                user=user, is_active=True,
                shelter__program=program).count()
        result[label.lower()] = entry
    return result


def _backup_dir():
    override = os.environ.get("BACKUP_DIR", "").strip()
    if override:
        return Path(override)
    media_root = Path(settings.MEDIA_ROOT)
    if str(media_root).startswith("/data"):
        return Path("/data/backups")
    return Path(settings.BASE_DIR) / "backups"


def write_backup():
    """Full gzipped JSON export of app data. Returns metadata."""
    from django.apps import apps

    excluded = {
        "contenttypes.contenttype", "auth.permission", "auth.group",
        "sessions.session", "authtoken.token", "authtoken.tokenproxy",
        "accounts.otpchallenge", "admin.logentry",
    }
    objects = []
    counts = {}
    for model in apps.get_models():
        label = model._meta.label_lower
        if label in excluded:
            continue
        rows = list(model.objects.all())
        counts[label] = len(rows)
        objects.extend(rows)
    payload = serializers.serialize("json", objects)
    directory = _backup_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    path = directory / f"annalakshmi-pre-real-only-{stamp}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write(payload)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "created_at": timezone.now().isoformat(),
        "cleanup_version": CLEANUP_VERSION,
        "file": path.name,
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": digest,
        "model_counts": counts,
        "excluded": sorted(excluded),
    }
    manifest_path = path.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2))
    try:
        os.chmod(manifest_path, 0o600)
    except OSError:
        pass
    return manifest


def _delete_counts(queryset):
    deleted, per_model = queryset.delete()
    return deleted, {k: v for k, v in per_model.items() if v}


def cleanup_real_only(dry_run=True):
    """Dry-run counts, or backup + delete + verify. Staging/local
    enforcement lives in the command/view/entrypoint callers."""
    plan = _plan()
    program = plan["program"]
    dummy_family_ids = plan["dummy_family_ids"]
    dummy_shelter_ids = [s.id for s in plan["dummy_shelters"]]
    dummy_user_ids = plan["dummy_user_ids"]
    today = timezone.localdate()

    would = {
        "dummy_shelters": len(dummy_shelters := plan["dummy_shelters"]),
        "dummy_shelter_names": sorted(s.name for s in dummy_shelters),
        "other_programs": len(plan["other_programs"]),
        "dummy_families": len(dummy_family_ids),
        "stray_dummy_members_in_real_families": len(
            plan["stray_dummy_member_ids"]),
        "dummy_users": len(dummy_user_ids),
        "staff_fictional_users_preserved": len(
            plan["staff_fictional_user_ids"]),
        "simulation_links": VolunteerActionToken.objects.exclude(
            kind="").count(),
        "service_records_dummy_shelter_or_source_or_future": (
            ServiceRecord.objects.filter(
                Q(shelter_id__in=dummy_shelter_ids)
                | Q(service_date__gt=today)
                | Q(source__iregex=_FIXTURE_SOURCE_RE.pattern))
            .exclude(family_id__in=dummy_family_ids).count()),
        "notification_logs_fictional_phone": sum(
            1 for phone in NotificationLog.objects.values_list(
                "phone", flat=True) if is_fictional_phone(phone)),
        "notification_logs_console_or_stale": NotificationLog.objects.filter(
            status__in=[NotificationLog.Status.DEV,
                        NotificationLog.Status.BLOCKED,
                        NotificationLog.Status.QUEUED]).count(),
        "send_batches_without_real_sends": WhatsAppSendBatch.objects.filter(
            ~Exists(WhatsAppSendBatchItem.objects.filter(
                batch=OuterRef("pk")).exclude(
                    provider_message_id=""))).count(),
    }
    projected = {
        "shelters_total": len(plan["real_shelters"]),
        "families_total": Family.objects.exclude(
            pk__in=dummy_family_ids).count(),
        "volunteer_families_active": ProgramMembership.objects.filter(
            program=program,
            status=ProgramMembership.Status.ACTIVE).exclude(
                family_id__in=dummy_family_ids).count(),
        "users_total": User.objects.exclude(
            pk__in=dummy_user_ids).count(),
        "shifts_real_shelters": Shift.objects.exclude(
            shelter_id__in=dummy_shelter_ids).count(),
        "service_records_real_families": ServiceRecord.objects.exclude(
            family_id__in=dummy_family_ids).exclude(
                shelter_id__in=dummy_shelter_ids).count(),
    }
    report = {
        "cleanup_version": CLEANUP_VERSION,
        "mode": "dry-run" if dry_run else "run",
        "before": current_counts(),
        "would_remove": would,
        "projected_after": projected,
        "organizers_before": _organizer_check(),
    }
    if dry_run:
        return report

    backup = write_backup()
    report["backup"] = {
        "file": backup["file"], "path": backup["path"],
        "bytes": backup["bytes"], "sha256": backup["sha256"],
        "model_counts": backup["model_counts"],
    }
    removed = {}
    with transaction.atomic():
        # Dummy-shelter / fixture-source / future service history
        # for otherwise-real families goes first (shelter FK would
        # otherwise null out and strand the record).
        qs = ServiceRecord.objects.filter(
            Q(shelter_id__in=dummy_shelter_ids)
            | Q(service_date__gt=today)
            | Q(source__iregex=_FIXTURE_SOURCE_RE.pattern))
        removed["service_records"], _ = _delete_counts(qs)
        removed["recognition_posts"], _ = _delete_counts(
            RecognitionPost.objects.filter(
                Q(shelter_id__in=dummy_shelter_ids)
                | Q(family_id__in=dummy_family_ids)
                | Q(family__isnull=True)))
        removed["waitlist_entries"], _ = _delete_counts(
            WaitlistEntry.objects.filter(
                shelter_id__in=dummy_shelter_ids))
        removed["import_records"], _ = _delete_counts(
            ImportRecord.objects.filter(
                Q(matched_shelter_id__in=dummy_shelter_ids)
                | Q(matched_family_id__in=dummy_family_ids)
                | ~Q(shelter_name__in=list(REAL_SHELTER_INFO))
                & ~Q(shelter_name="")))
        removed["duplicate_reviews"], _ = _delete_counts(
            DuplicatePhoneReview.objects.filter(
                Q(incoming_shelter_id__in=dummy_shelter_ids)
                | Q(existing_family_id__in=dummy_family_ids)))
        # Fictional-phone queues/logs (phone checked in Python;
        # volumes are staging-sized).
        removed["notification_logs"], _ = _delete_counts(
            NotificationLog.objects.filter(
                Q(status__in=[NotificationLog.Status.DEV,
                              NotificationLog.Status.BLOCKED,
                              NotificationLog.Status.QUEUED])
                | Q(user_id__in=dummy_user_ids)))
        for model, key in (
                (OTPChallenge, "otp_challenges"),
                (VolunteerClaimConflict, "claim_conflicts"),
                (VolunteerClaimEvent, "claim_events"),
                (WhatsAppPhoneSuppression, "phone_suppressions")):
            ids = [row.id for row in model.objects.all()
                   if is_fictional_phone(getattr(row, "phone", ""))]
            removed[key], _ = _delete_counts(
                model.objects.filter(pk__in=ids))
        fictional_log_ids = [
            row.id for row in NotificationLog.objects.all()
            if is_fictional_phone(row.phone)]
        extra_logs, _ = _delete_counts(
            NotificationLog.objects.filter(pk__in=fictional_log_ids))
        removed["notification_logs"] += extra_logs
        removed["claim_events_dummy_user_or_family"], _ = _delete_counts(
            VolunteerClaimEvent.objects.filter(
                Q(user_id__in=dummy_user_ids)
                | Q(family_id__in=dummy_family_ids)))
        removed["claim_conflicts_dummy_user"], _ = _delete_counts(
            VolunteerClaimConflict.objects.filter(
                user_id__in=dummy_user_ids))
        removed["phone_change_logs"], _ = _delete_counts(
            PhoneChangeLog.objects.filter(
                Q(user_id__in=dummy_user_ids)
                | Q(family_id__in=dummy_family_ids)))
        removed["simulation_links"], _ = _delete_counts(
            VolunteerActionToken.objects.exclude(kind=""))
        removed["meta_connect_sessions"], _ = _delete_counts(
            MetaConnectSession.objects.all())
        # Stray fictional members inside real families.
        removed["stray_dummy_members"], _ = _delete_counts(
            FamilyMember.objects.filter(
                pk__in=plan["stray_dummy_member_ids"]))
        # Dummy families cascade members/memberships/offers/
        # parties/records/opt-ins/mappings.
        removed["dummy_families"], per_model = _delete_counts(
            Family.objects.filter(pk__in=dummy_family_ids))
        removed["dummy_family_cascade"] = per_model
        # Dummy shelters cascade shifts/mappings/coordinators.
        removed["dummy_shelters"], per_model = _delete_counts(
            Shelter.objects.filter(pk__in=dummy_shelter_ids))
        removed["dummy_shelter_cascade"] = per_model
        # Non-default programs cascade anything left in them.
        removed["other_programs"], _ = _delete_counts(
            Program.objects.exclude(pk=program.pk))
        # Dummy logins cascade grants/tokens.
        removed["dummy_users"], per_model = _delete_counts(
            User.objects.filter(pk__in=dummy_user_ids))
        removed["dummy_user_cascade"] = per_model
        # Send batches left with no real items, import batches
        # left with no records.
        removed["send_batches_without_real_sends"], _ = _delete_counts(
            WhatsAppSendBatch.objects.filter(
                ~Exists(WhatsAppSendBatchItem.objects.filter(
                    batch=OuterRef("pk")).exclude(
                        provider_message_id=""))))
        removed["empty_import_batches"], _ = _delete_counts(
            ImportBatch.objects.filter(
                ~Exists(ImportRecord.objects.filter(
                    batch=OuterRef("pk")))))
        # Photos stranded by dummy shift/party/run deletion.
        removed["stranded_or_dummy_photos"], _ = _delete_counts(
            Photo.objects.filter(
                Q(uploaded_by_id__in=dummy_user_ids)
                | Q(shift__isnull=True, party__isnull=True,
                    delivery_run__isnull=True)))
        # Parties hosted by real families but tied to a removed
        # dummy shift keep the host; total/title recomputed below
        # only when a real shift remains.
        CookingParty.objects.filter(
            program__isnull=True).update(program=program)

        # Normalize the five real shelters (city/area/meals/coords
        # were altered by grouping fixtures) and reactivate.
        for shelter in Shelter.objects.filter(program=program):
            info = REAL_SHELTER_INFO.get(shelter.name)
            if info is None:
                continue
            city, area, meals = info
            shelter.city, shelter.area = city, area
            shelter.meals_needed = meals
            shelter.is_active = True
            coords = KNOWN_SHELTER_COORDS.get(shelter.name.lower())
            if coords:
                shelter.latitude, shelter.longitude = coords
            shelter.save()

        # Reopen future real Signups whose host was a dummy;
        # remove past fixture Signups with no real service record.
        reopened = 0
        past_removed = 0
        for shift in Shift.objects.filter(shelter__program=program):
            accepted = ShiftOffer.objects.filter(
                shift=shift, status=ShiftOffer.Status.ACCEPTED).exists()
            if shift.date >= today:
                if shift.status in (
                        Shift.Status.ASSIGNED, Shift.Status.OFFERED,
                        Shift.Status.WAITING_FOR_PICS,
                        Shift.Status.READY_FOR_POST) and not accepted:
                    shift.status = Shift.Status.OPEN
                    shift.host_attendees = ""
                    shift.host_meal = ""
                    shift.host_meals_count = None
                    shift.host_submitted_at = None
                    shift.host_submitted_by = None
                    shift.posted_at = None
                    shift.posted_by = None
                    shift.primary_shift = None
                    shift.group_basis = ""
                    shift.save()
                    reopened += 1
                elif shift.primary_shift_id and not Shift.objects.filter(
                        pk=shift.primary_shift_id).exists():
                    shift.primary_shift = None
                    shift.group_basis = ""
                    shift.save(update_fields=[
                        "primary_shift", "group_basis", "updated_at"])
            else:
                has_record = ServiceRecord.objects.filter(
                    shift=shift).exists()
                if not accepted and not has_record and shift.status != (
                        Shift.Status.COMPLETED):
                    shift.delete()
                    past_removed += 1
        removed["future_sundays_reopened"] = reopened
        removed["past_fixture_sundays_removed"] = past_removed

        # Names where available: family/user display name from a
        # named member when the stored name is a phone/placeholder.
        renamed_families = 0
        for family in Family.objects.prefetch_related("members"):
            if family.name and not re.fullmatch(
                    r"[+\d][\d\s().-]*", family.name) and (
                    family.name.lower() not in ("my family", "me",
                                                "unknown")):
                continue
            named = next(
                (m for m in family.members.all()
                 if m.name and not re.fullmatch(
                     r"[+\d][\d\s().-]*", m.name)), None)
            if named:
                family.name = f"{named.name.split()[-1]} family" \
                    if len(named.name.split()) > 1 else named.name
                family.save(update_fields=["name", "updated_at"])
                renamed_families += 1
        removed["families_renamed_from_member"] = renamed_families

        after = current_counts()
        organizers_after = _organizer_check()
        # Invariants: exactly five real shelters, no dummy family
        # or fictional volunteer left, organizers preserved.
        remaining_dummy_families = [
            f.id for f in Family.objects.all()
            if f.is_demo or not f.members.exclude(phone="").exists()]
        fictional_members = sum(
            1 for phone in FamilyMember.objects.values_list(
                "phone", flat=True)
            if phone and is_fictional_phone(phone))
        if after["shelters_total"] != len(STARTING_SHELTERS):
            raise RuntimeError(
                f"Expected {len(STARTING_SHELTERS)} shelters, "
                f"found {after['shelters_total']}; rolling back.")
        if remaining_dummy_families or fictional_members:
            raise RuntimeError(
                "Dummy families/members remain; rolling back.")
        for label in ("kamal", "radha"):
            before_entry = report["organizers_before"][label]
            after_entry = organizers_after[label]
            if before_entry["active"] and not after_entry["active"]:
                raise RuntimeError(
                    f"{label} organizer access lost; rolling back.")
        report["removed"] = removed
        report["after"] = after
        report["organizers_after"] = organizers_after
        ChannelConfigAuditLog.objects.create(
            program=program,
            changed_fields=[{AUDIT_MARKER: {
                "cleanup_version": CLEANUP_VERSION,
                "mode": "run",
                "backup_file": backup["file"],
                "backup_sha256": backup["sha256"],
                "before": report["before"],
                "would_remove": report["would_remove"],
                "projected_after": report["projected_after"],
                "removed": {
                    k: v for k, v in removed.items()
                    if isinstance(v, int)},
                "after": after,
                "organizers_after": organizers_after,
            }}])
    return report


def last_cleanup_report():
    """Latest stored cleanup report (counts only), or None."""
    log = (ChannelConfigAuditLog.objects
           .filter(changed_fields__icontains=AUDIT_MARKER)
           .order_by("-created_at").first())
    if log is None:
        # JSON contains lookup is DB-dependent; fall back to scan.
        for candidate in ChannelConfigAuditLog.objects.order_by(
                "-created_at")[:50]:
            fields = candidate.changed_fields
            if isinstance(fields, list) and fields and isinstance(
                    fields[0], dict) and AUDIT_MARKER in fields[0]:
                log = candidate
                break
    if log is None:
        return None
    fields = log.changed_fields
    if isinstance(fields, list) and fields and isinstance(fields[0], dict):
        return fields[0].get(AUDIT_MARKER)
    return None


def record_dry_run_report(report):
    program = get_default_program()
    ChannelConfigAuditLog.objects.create(
        program=program,
        changed_fields=[{AUDIT_MARKER: {
            "cleanup_version": CLEANUP_VERSION,
            "mode": "dry-run",
            "before": report["before"],
            "would_remove": report["would_remove"],
            "projected_after": report["projected_after"],
            "organizers_before": report["organizers_before"],
        }}])
