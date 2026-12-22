"""Merge same-name volunteers; link same-Sunday cooks into parties.

Kamal, Dec 20, 2026: too many volunteers share a name and are
likely the same person, so merge them; and several people mapped
to the same Sunday likely cooked together in a party that served
multiple shelters, so link them.

    python manage.py merge_duplicates [--program sewa-annalakshmi]
        [--dry-run] [--confirm-production]
        [--skip-parties] [--skip-merge]

Same-name merge safeguards:
- Exact normalized FULL name only (at least two name tokens;
  case / "~" / "ji" / punctuation differences normalized away).
  Single first names, generic names ("Unknown", "Volunteer", ...)
  and phone-as-name records are never merged.
- Several distinct phones still merge (likely one person, two
  numbers): every phone is kept as a family-member contact number
  and the surviving family is flagged in notes for Core review.
- History, awards, memberships and opt-ins combine via
  merge_families; duplicate service records (same family, shelter,
  date, kind) are dropped, never double-counted.
- Duplicate members left by a merge (same name, no phone/login of
  their own) are folded into the kept member.

Party linking:
- Verified past service records in the program are grouped by
  date. A date with two or more distinct families becomes one
  completed cooking party: host is deterministic (an Organizer
  family first, then most past services, then earliest record),
  the other families are accepted guests.
- Each family's existing service record is linked to the party
  (shelter and meals unchanged), so party service counts for
  everyone and no history is duplicated. Shelters served that
  Sunday are listed in the party notes.
- Records already linked to a real party are never stolen; a date
  whose records point at several different parties is left alone.

Idempotent, one transaction, counts only printed (no names or
phones). --dry-run rolls back. Production needs
--confirm-production.
"""
from collections import defaultdict

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.core.management.commands.cleanup_names import is_phone_name, normalized_name
from apps.families.merge import merge_families
from apps.families.models import Family
from apps.programs.models import Program, get_default_program
from apps.shifts.models import CookingParty, JoinRequest, ServiceRecord

SOURCE = "merge_duplicates"
MULTI_PHONE_NOTE = ("Merged same-name records with multiple phone "
                    "numbers — Core review: likely one person, "
                    "keep or split the numbers.")
PARTY_MARKER = "Imported party link (merge_duplicates)"
_GENERIC = {
    "unknown", "volunteer", "volunteers", "family", "guest",
    "guests", "sewa", "annalakshmi", "group", "team", "shelter",
    "cook", "cooks", "delivery", "donor", "anonymous", "none",
    "na", "tbd", "test", "demo",
}


def merge_key(name):
    """Normalized full-name key, or '' when not safe to merge."""
    if not name or is_phone_name(name):
        return ""
    key = normalized_name(name)
    tokens = key.split()
    if len(tokens) < 2:
        return ""
    if any(token in _GENERIC for token in tokens):
        return ""
    return key


class Command(BaseCommand):
    help = ("Merge same-full-name volunteer families (multi-phone "
            "kept + flagged for Core) and link same-Sunday cooks "
            "into cooking parties. Counts only.")

    def add_arguments(self, parser):
        parser.add_argument("--program", metavar="SLUG")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--confirm-production", action="store_true")
        parser.add_argument("--skip-parties", action="store_true")
        parser.add_argument("--skip-merge", action="store_true")

    def handle(self, *args, **options):
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not options["confirm_production"]:
            raise CommandError(
                "merge_duplicates refuses production without "
                "--confirm-production. Dry-run first.")
        self.counts = {
            "families_scanned": 0,
            "same_name_groups": 0,
            "families_merged": 0,
            "multi_phone_groups": 0,
            "multi_phone_flagged": 0,
            "phones_kept": 0,
            "duplicate_members_folded": 0,
            "duplicate_rows_dropped_on_merge": 0,
            "skipped_unsafe_name_groups": 0,
            "families_after": 0,
            "party_dates_scanned": 0,
            "parties_created": 0,
            "parties_existing": 0,
            "party_guests_added": 0,
            "party_records_linked": 0,
            "party_shelters_linked": 0,
            "party_dates_skipped_existing_parties": 0,
            "errors": 0,
        }
        with transaction.atomic():
            program = self._program(options["program"])
            if not options["skip_merge"]:
                self._merge_same_name(program)
            if not options["skip_parties"]:
                self._link_parties(program)
            self.counts["families_after"] = Family.objects.filter(
                program_memberships__program=program).distinct().count()
            prefix = "DRY RUN (nothing written) " if options["dry_run"] \
                else ""
            self.stdout.write(
                f"{prefix}merge_duplicates program={program.slug} "
                f"environment={environment}")
            for key, value in self.counts.items():
                self.stdout.write(f"  {key}={value}")
            if options["dry_run"]:
                transaction.set_rollback(True)

    def _program(self, slug):
        if not slug:
            return get_default_program()
        program = Program.objects.filter(slug=slug).first()
        if program is None:
            raise CommandError(f"No program with slug {slug!r}.")
        return program

    # -- same-name merge -------------------------------------------------

    def _merge_same_name(self, program):
        families = list(Family.objects.filter(
            program_memberships__program=program).distinct()
            .prefetch_related("members", "service_records"))
        self.counts["families_scanned"] = len(families)
        groups, unsafe = defaultdict(list), defaultdict(list)
        for family in families:
            key = merge_key(family.name)
            if key:
                groups[key].append(family)
            elif normalized_name(family.name):
                unsafe[normalized_name(family.name)].append(family)
        self.counts["skipped_unsafe_name_groups"] = sum(
            1 for group in unsafe.values() if len(group) > 1)
        for group in groups.values():
            if len(group) < 2:
                continue
            self.counts["same_name_groups"] += 1
            surviving = sorted(group, key=self._survivor_rank)[0]
            for absorbed in group:
                if absorbed.pk == surviving.pk:
                    continue
                result = merge_families(surviving, absorbed)
                self.counts["families_merged"] += 1
                self.counts["duplicate_rows_dropped_on_merge"] += \
                    result.get("duplicate_rows_dropped", 0)
            surviving.refresh_from_db()
            self._fold_duplicate_members(surviving)
            phones = {m.phone for m in surviving.members.all() if m.phone}
            self.counts["phones_kept"] += len(phones)
            if len(phones) > 1:
                self.counts["multi_phone_groups"] += 1
                if MULTI_PHONE_NOTE not in surviving.notes:
                    surviving.notes = (
                        surviving.notes + "\n" + MULTI_PHONE_NOTE).strip()
                    surviving.save(update_fields=["notes", "updated_at"])
                    self.counts["multi_phone_flagged"] += 1

    @staticmethod
    def _survivor_rank(family):
        members = list(family.members.all())
        return (
            0 if any(m.user_id for m in members) else 1,
            0 if any(m.phone for m in members) else 1,
            -len(family.service_records.all()),
            family.created_at,
            str(family.pk),
        )

    def _fold_duplicate_members(self, family):
        """Fold same-name members with no phone/login of their own."""
        by_name = defaultdict(list)
        for member in family.members.all():
            key = normalized_name(member.name)
            if key and not is_phone_name(member.name):
                by_name[key].append(member)
        for members in by_name.values():
            if len(members) < 2:
                continue
            keep = sorted(members, key=lambda m: (
                0 if m.user_id else 1, 0 if m.phone else 1,
                0 if m.is_primary else 1, m.created_at, str(m.pk)))[0]
            for member in members:
                if member.pk == keep.pk:
                    continue
                if member.phone or member.user_id:
                    continue  # distinct contact number: keep + flag
                member.delete()
                self.counts["duplicate_members_folded"] += 1

    # -- same-Sunday party linking ----------------------------------------

    def _organizer_family_ids(self, program):
        from apps.programs.models import ProgramSupervisor
        from apps.shelters.models import CoordinatorAssignment

        user_ids = set(ProgramSupervisor.objects.filter(
            program=program).values_list("user_id", flat=True))
        user_ids |= set(CoordinatorAssignment.objects.filter(
            shelter__program=program).values_list("user_id", flat=True))
        return set(Family.objects.filter(
            members__user_id__in=user_ids).values_list("id", flat=True))

    def _link_parties(self, program):
        today = timezone.localdate()
        records = list(ServiceRecord.objects.filter(
            verified=True, service_date__lte=today,
            family__program_memberships__program=program)
            .select_related("family", "shelter", "shift")
            .distinct().order_by("service_date", "created_at"))
        by_date = defaultdict(list)
        for record in records:
            by_date[record.service_date].append(record)
        organizer_ids = self._organizer_family_ids(program)
        service_counts = defaultdict(int)
        for record in records:
            service_counts[record.family_id] += 1

        for date, day_records in sorted(by_date.items()):
            family_ids = {r.family_id for r in day_records}
            if len(family_ids) < 2:
                continue
            self.counts["party_dates_scanned"] += 1
            marker = f"{PARTY_MARKER}: {date.isoformat()}"
            party = CookingParty.objects.filter(
                program=program, date=date,
                notes__contains=marker).first()
            linked_parties = {r.party_id for r in day_records if r.party_id}
            if party is None and len(linked_parties) > 1:
                self.counts["party_dates_skipped_existing_parties"] += 1
                continue
            if party is None and len(linked_parties) == 1:
                party = CookingParty.objects.get(pk=linked_parties.pop())
                self.counts["parties_existing"] += 1
            # One record per family for host/guest purposes; extra
            # shelter records of the same family link to the party too.
            first_by_family = {}
            for record in day_records:
                first_by_family.setdefault(record.family_id, record)
            if party is None:
                host_record = sorted(
                    first_by_family.values(),
                    key=lambda r: (
                        0 if r.family_id in organizer_ids else 1,
                        -service_counts[r.family_id],
                        r.created_at, str(r.family_id)))[0]
                shelters = sorted({r.shelter.name for r in day_records
                                   if r.shelter_id})
                party = CookingParty.objects.create(
                    host_family_id=host_record.family_id,
                    program=program,
                    shift_id=host_record.shift_id,
                    title=f"Cook together — {date:%b %d, %Y}",
                    date=date,
                    capacity_guests=max(8, len(family_ids) - 1),
                    status=CookingParty.Status.COMPLETED,
                    notes=(f"{marker}. Same-Sunday cooks linked as one "
                           f"party ({SOURCE}); shelters served: "
                           + ", ".join(shelters) + "."))
                self.counts["parties_created"] += 1
                self.counts["party_shelters_linked"] += len(shelters)
            else:
                if PARTY_MARKER not in party.notes:
                    self.counts["parties_existing"] += 1
            for family_id in family_ids:
                if family_id == party.host_family_id:
                    continue
                _, created = JoinRequest.objects.get_or_create(
                    party=party, family_id=family_id,
                    defaults={"status": JoinRequest.Status.ACCEPTED,
                              "responded_at": timezone.now(),
                              "message": f"Linked by {SOURCE}."})
                if created:
                    self.counts["party_guests_added"] += 1
            for record in day_records:
                if record.party_id is None:
                    record.party = party
                    record.save(update_fields=["party", "updated_at"])
                    self.counts["party_records_linked"] += 1
