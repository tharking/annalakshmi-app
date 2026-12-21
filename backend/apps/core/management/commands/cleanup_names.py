"""Clean imported volunteer names (Kamal, Dec 20, 2026).

Imported history named whole cooking groups in one field
("Person One, Person Two, Person Three") and many WhatsApp roster
rows had no name at all, so the phone number became the name.
This operator command fixes what can be fixed confidently and
flags the rest for Core-group cleanup. It never invents a name.

    python manage.py cleanup_names [--program sewa-annalakshmi]
        [--resolved-names phone-name-resolution.csv] [--dry-run]
        [--confirm-production]

What it does, idempotently, inside one transaction:
- Splits multi-person family/member names (comma, slash, &, "and",
  semicolon) into individual FamilyMembers of the SAME family, so
  service history and awards stay with the family. The primary
  member becomes the first person; extra people are added with no
  phone (their numbers, when known, merge in later by the family
  merge rule). Family display name becomes the first person.
- Strips the WhatsApp "~" push-name marker from names.
- Applies operator-supplied resolved names (CSV: phone,
  resolved_name) ONLY where the current name is the phone number
  itself (family, member, and login user). Real names are never
  overwritten.
- Merges exact name-variant duplicate families (case / "~" / "ji"
  / punctuation differences) when exactly one of them has a phone
  and the rest are name-only history records. Duplicates where
  several families have phones are counted and left for a human:
  they may be namesakes or one person with two numbers.
- Flags remaining phone-as-name families in family notes
  ("Name needed (Core cleanup)") so Organizers can work the list;
  the phone stays as the name until a person claims the record or
  Core supplies a name.

Counts only are printed; no names or phones. --dry-run rolls back.
Production requires --confirm-production.
"""
import csv
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.core.utils import normalize_phone
from apps.families.merge import merge_families
from apps.families.models import Family, FamilyMember
from apps.programs.models import Program, get_default_program

SOURCE = "cleanup_names"
NAME_NEEDED_NOTE = "Name needed (Core cleanup): phone number is the name."
_PHONEISH_RE = re.compile(r"^\+?[\d\s\-()]{7,}$")
_SPLIT_RE = re.compile(r"\s*(?:,|/|;|&|\band\b)\s*", re.IGNORECASE)
_GENERIC = {"family", "the", "sewa", "annalakshmi", "volunteer",
            "volunteers", "group", "team"}


def is_phone_name(value):
    return bool(value and _PHONEISH_RE.match(value.strip()))


def clean_person(token):
    token = (token or "").strip().strip("~").strip(" .-")
    token = re.sub(r"\s+", " ", token)
    if not token or is_phone_name(token):
        return ""
    if token.lower() in _GENERIC:
        return ""
    # Title-case only all-lower/all-upper tokens; keep mixed case
    # (Mc..., hyphenated, initials) as supplied.
    if token.islower() or token.isupper():
        token = token.title()
    return token


def parse_people(value):
    """Split a multi-person name field into individual people."""
    if not value or is_phone_name(value):
        return []
    people, seen = [], set()
    for token in _SPLIT_RE.split(value):
        person = clean_person(token)
        key = person.lower()
        if person and key not in seen:
            seen.add(key)
            people.append(person)
    return people


def normalized_name(value):
    value = (value or "").lower().lstrip("~")
    value = re.sub(r"\b(ji|family|the)\b", " ", value)
    value = re.sub(r"[^a-z ]", " ", value)
    return " ".join(value.split())


class Command(BaseCommand):
    help = ("Split multi-person imported names into family members, "
            "apply resolved names for phone-as-name records, merge "
            "safe name-variant duplicates, flag the rest. Counts only.")

    def add_arguments(self, parser):
        parser.add_argument("--program", metavar="SLUG")
        parser.add_argument("--resolved-names", metavar="CSV",
                            help="phone,resolved_name CSV from WhatsApp "
                                 "contacts/roster resolution.")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--confirm-production", action="store_true")

    def handle(self, *args, **options):
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not options["confirm_production"]:
            raise CommandError(
                "cleanup_names refuses production without "
                "--confirm-production. Dry-run first.")
        resolved = {}
        if options["resolved_names"]:
            try:
                text = Path(options["resolved_names"]).read_text(
                    encoding="utf-8-sig")
            except OSError as exc:
                raise CommandError(f"cannot read resolved names: {exc}") \
                    from exc
            for row in csv.DictReader(text.splitlines()):
                row = {(k or "").strip().lower(): (v or "").strip()
                       for k, v in row.items() if k}
                phone = normalize_phone(row.get("phone", ""))
                name = clean_person(row.get("resolved_name", ""))
                if phone and name:
                    resolved[phone] = name

        self.counts = {
            "families_scanned": 0, "multi_person_families": 0,
            "members_added": 0, "families_renamed": 0,
            "members_renamed": 0, "tilde_stripped": 0,
            "resolved_names_applied": 0, "users_renamed": 0,
            "variant_families_merged": 0,
            "duplicate_rows_dropped_on_merge": 0,
            "variant_groups_left_for_human": 0,
            "phone_name_families_before": 0,
            "phone_name_families_after": 0,
            "phone_name_flagged": 0, "errors": 0,
        }
        with transaction.atomic():
            program = self._program(options["program"])
            families = list(Family.objects.filter(
                program_memberships__program=program).distinct()
                .prefetch_related("members"))
            self.counts["families_scanned"] = len(families)
            self.counts["phone_name_families_before"] = sum(
                1 for f in families if is_phone_name(f.name))
            for family in families:
                self._split_family(family)
            if resolved:
                self._apply_resolved(resolved)
            self._merge_variants(program)
            self._flag_phone_names(program)
            remaining = Family.objects.filter(
                program_memberships__program=program).distinct()
            self.counts["phone_name_families_after"] = sum(
                1 for f in remaining if is_phone_name(f.name))
            prefix = "DRY RUN (nothing written) " if options["dry_run"] \
                else ""
            self.stdout.write(
                f"{prefix}cleanup_names program={program.slug} "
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

    def _split_family(self, family):
        members = list(family.members.all())
        primary = next((m for m in members if m.is_primary),
                       members[0] if members else None)
        people = parse_people(family.name)
        if primary is not None:
            for person in parse_people(primary.name):
                if person.lower() not in {p.lower() for p in people}:
                    people.append(person)
        if len(people) >= 2:
            self.counts["multi_person_families"] += 1
            # Primary carrying the group string becomes person one
            # first, so she is not added again as a new member.
            if primary is not None and len(parse_people(primary.name)) >= 2:
                primary.name = people[0]
                primary.save(update_fields=["name", "updated_at"])
                self.counts["members_renamed"] += 1
            existing = {normalized_name(m.name) for m in members}
            for person in people:
                if normalized_name(person) in existing:
                    continue
                if primary is not None and is_phone_name(primary.name):
                    primary.name = person
                    primary.save(update_fields=["name", "updated_at"])
                    existing.add(normalized_name(person))
                    self.counts["members_renamed"] += 1
                    continue
                FamilyMember.objects.create(
                    family=family, user=None, name=person,
                    relationship=FamilyMember.Relationship.OTHER,
                    phone="", is_primary=False,
                    profile_details_source=SOURCE)
                existing.add(normalized_name(person))
                self.counts["members_added"] += 1
            if family.name != people[0]:
                family.name = people[0]
                family.save(update_fields=["name", "updated_at"])
                self.counts["families_renamed"] += 1
            return
        # Single person: strip "~" marker / tidy case only.
        if people and family.name.strip().startswith("~"):
            family.name = people[0]
            family.save(update_fields=["name", "updated_at"])
            self.counts["tilde_stripped"] += 1
            self.counts["families_renamed"] += 1
        for member in members:
            if member.name.strip().startswith("~"):
                person = clean_person(member.name)
                if person:
                    member.name = person
                    member.save(update_fields=["name", "updated_at"])
                    self.counts["tilde_stripped"] += 1
                    self.counts["members_renamed"] += 1

    def _apply_resolved(self, resolved):
        for phone, name in resolved.items():
            for member in FamilyMember.objects.filter(phone=phone) \
                    .select_related("family"):
                if is_phone_name(member.name):
                    member.name = name
                    member.save(update_fields=["name", "updated_at"])
                    self.counts["members_renamed"] += 1
                    self.counts["resolved_names_applied"] += 1
                family = member.family
                if is_phone_name(family.name):
                    family.name = name
                    family.save(update_fields=["name", "updated_at"])
                    self.counts["families_renamed"] += 1
            for user in User.objects.filter(phone=phone):
                if is_phone_name(user.name) or not user.name:
                    user.name = name
                    user.save(update_fields=["name", "updated_at"])
                    self.counts["users_renamed"] += 1

    def _merge_variants(self, program):
        families = list(Family.objects.filter(
            program_memberships__program=program).distinct()
            .prefetch_related("members"))
        groups = {}
        for family in families:
            key = normalized_name(family.name)
            if key and not is_phone_name(family.name):
                groups.setdefault(key, []).append(family)
        for group in groups.values():
            if len(group) < 2:
                continue
            with_phone = [f for f in group
                          if any(m.phone for m in f.members.all())]
            if len(with_phone) != 1:
                # Namesakes or one person, two numbers: human call.
                self.counts["variant_groups_left_for_human"] += 1
                continue
            surviving = with_phone[0]
            for absorbed in group:
                if absorbed.pk != surviving.pk:
                    result = merge_families(surviving, absorbed)
                    self.counts["variant_families_merged"] += 1
                    self.counts["duplicate_rows_dropped_on_merge"] += \
                        result.get("duplicate_rows_dropped", 0)

    def _flag_phone_names(self, program):
        families = Family.objects.filter(
            program_memberships__program=program).distinct()
        for family in families:
            if is_phone_name(family.name) \
                    and NAME_NEEDED_NOTE not in family.notes:
                family.notes = (family.notes + "\n" +
                                NAME_NEEDED_NOTE).strip()
                family.save(update_fields=["notes", "updated_at"])
                self.counts["phone_name_flagged"] += 1
