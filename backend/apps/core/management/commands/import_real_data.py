"""Import real volunteers / organizers / past services from CSV files.

Operator-run only (never wired to a request, never run with a
committed dataset: CSV paths are arguments, real phones/names stay
out of the repo). Idempotent: re-running the same files creates
nothing twice.

    python manage.py import_real_data \
        --volunteers volunteers.csv \
        --organizers organizers.csv \
        --services services.csv \
        [--program sewa-annalakshmi] [--replace-demo] [--dry-run]

Staging: run with --dry-run first, read the counts, then run for
real (add --replace-demo once to remove the seeded demo families /
555 demo logins before the real list lands).
Production: refuses to run when APP_ENVIRONMENT=production unless
--confirm-production is passed explicitly (dry-run first there too).

CSV columns (header row, case-insensitive, spaces/hyphens ok):
- volunteers: phone (required; aliases mobile/whatsapp/phone_number),
  name, family_name, email, shelter (preferred shelter name or slug),
  city, area. A blank name uses the phone number as the name.
  Creates a phone-only volunteer: family + primary member (no login
  account), active program membership, shelter mapping when a
  shelter is named, and a WhatsApp opt-in record of ``unknown`` --
  blocked from business-initiated messages until the welcome flow /
  an attestation records a basis. Import never attests opt-in and
  never sends or queues a welcome message, and never overrides an
  existing opt-in/opt-out or a removed membership.
- organizers: phone (required), name. Creates/reuses the login user
  and grants BOTH backend organizer roles -- ProgramSupervisor and
  a CoordinatorAssignment for every shelter in the program -- so
  the person presents simply as an Organizer with all-shelter scope
  and setup access. No family/volunteer profile is created.
- services: date (required; YYYY-MM-DD or MM/DD/YYYY), shelter
  (required; name or slug in the program), phone and/or name /
  family_name, meals (optional; defaults to the shelter's
  meals_needed). Creates the completed Shift (shelter+date), a
  completed assignment (ShiftOffer) and a verified ServiceRecord
  (kind=imported) so history and awards count it. A service row
  for someone not in the volunteers file creates their phone-only
  (or name-only, when no phone) volunteer record too.

Dedupe: people by normalized phone; services by family + date +
shelter (any existing ServiceRecord for that triple, whatever its
kind/source, makes the row a duplicate). Duplicate rows inside a
file are counted and skipped, not errors. Ambiguous rows (a phone
in several families, a name matching several families, a phone
that contradicts the named family, an unknown shelter, a bad
date/phone/meals value) are errors: the whole run is one
transaction, so any error rolls everything back -- fix the file
and re-run. --dry-run does the same work inside a transaction
that is always rolled back and prints the same counts.

--replace-demo additionally deletes seeded demo data first: demo
families (is_demo, or "Demo Family NN") with everything cascading
from them, and non-staff demo login users on fictional 555 numbers
(555-01xx, plus the seed's +1 555-010-xxxx range). Shelters, menus
and shifts are kept (they are the real starting shelters/schedule;
demo assignments/records cascade away with the demo families).
Without the flag nothing is ever deleted.
"""
import csv
import re
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.communications.optin import ensure_opt_in
from apps.core.management.commands.cleanup_names import (
    normalized_name,
    parse_people,
)
from apps.core.utils import mask_phone, normalize_phone
from apps.families.models import Family, FamilyMember
from apps.programs.models import (
    Program,
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.shelters.models import CoordinatorAssignment, Shelter, ShelterVolunteer
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer

SOURCE = "import_real_data"

_PHONE_COLUMNS = ("phone", "mobile", "whatsapp", "phone_number",
                  "mobile_number", "whatsapp_number", "contact_phone")
_NAME_COLUMNS = ("name", "full_name", "volunteer_name", "member_name",
                 "organizer_name")
_FAMILY_COLUMNS = ("family_name", "family")
_EMAIL_COLUMNS = ("email", "contact_email")
_SHELTER_COLUMNS = ("shelter", "preferred_shelter", "shelter_preference",
                    "shelter_name")
_DATE_COLUMNS = ("date", "service_date", "sunday", "day")
_MEALS_COLUMNS = ("meals", "meals_served", "meals_needed")

# Fictional demo numbers: NANP 555-0100..0199 in any area code, plus
# the seed's own +1 555-010-xxxx logins/families.
_DEMO_PHONE_RE = re.compile(r"^\+1(?:\d{3}55501\d{2}|555010\d{4})$")
_DEMO_FAMILY_RE = r"^Demo Family \d+$"


class RowError(Exception):
    """One bad CSV row; collected, then the whole run rolls back."""


def _pick(row, columns):
    for column in columns:
        value = (row.get(column) or "").strip()
        if value:
            return value
    return ""


def _read_csv(path, label, required_groups):
    """Rows as normalized dicts, or raise CommandError (no writes yet)."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise CommandError(f"{label}: cannot read {path}: {exc}") from exc
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        raise CommandError(f"{label}: {path} has no header row.")
    headers = {(h or "").strip().lower().replace(" ", "_").replace("-", "_")
               for h in reader.fieldnames if h}
    for group in required_groups:
        if not headers.intersection(group):
            raise CommandError(
                f"{label}: {path} is missing a {'/'.join(group)} column "
                f"(found: {', '.join(sorted(headers)) or 'none'}).")
    rows = []
    for raw in reader:
        row = {(k or "").strip().lower().replace(" ", "_").replace("-", "_"):
               (str(v).strip() if v is not None else "")
               for k, v in raw.items() if k}
        if any(row.values()):
            rows.append(row)
    return rows


def _valid_phone(raw, label):
    phone = normalize_phone(raw)
    digits = re.sub(r"\D", "", phone)
    if not 10 <= len(digits) <= 15:
        raise RowError(f"{label}: a valid phone is required "
                       f"(got {mask_phone(phone) or 'blank'}).")
    return phone


def _parse_date(raw, label):
    value = (raw or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%b %d, %Y",
                "%B %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    # ISO datetime: keep the date part.
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        raise RowError(f"{label}: unparseable date {value!r} "
                       "(use YYYY-MM-DD).") from None


class Command(BaseCommand):
    help = ("Import real volunteers/organizers/past services from CSV "
            "paths, idempotently. See docs/import-real-data.md.")

    def add_arguments(self, parser):
        parser.add_argument("--volunteers", metavar="CSV",
                            help="Volunteers CSV path.")
        parser.add_argument("--organizers", metavar="CSV",
                            help="Organizers CSV path.")
        parser.add_argument("--services", metavar="CSV",
                            help="Past services CSV path.")
        parser.add_argument("--program", metavar="SLUG",
                            help="Program slug (default: the default "
                                 "Annalakshmi by Sewa Seattle).")
        parser.add_argument("--replace-demo", action="store_true",
                            help="Delete seeded demo families and 555 "
                                 "demo logins first. Nothing is deleted "
                                 "without this flag.")
        parser.add_argument("--dry-run", action="store_true",
                            help="Report counts and errors, write nothing.")
        parser.add_argument("--confirm-production", action="store_true",
                            help="Required to run at all when "
                                 "APP_ENVIRONMENT=production.")

    def handle(self, *args, **options):
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not options["confirm_production"]:
            raise CommandError(
                "import_real_data refuses to run with "
                "APP_ENVIRONMENT=production without --confirm-production. "
                "Run --dry-run --confirm-production first and read the "
                "counts before importing for real.")
        if not any(options[key] for key in
                   ("volunteers", "organizers", "services", "replace_demo")):
            raise CommandError(
                "Nothing to do: pass at least one of --volunteers, "
                "--organizers, --services, --replace-demo.")

        volunteer_rows = (_read_csv(options["volunteers"], "volunteers",
                                    [_PHONE_COLUMNS])
                          if options["volunteers"] else [])
        organizer_rows = (_read_csv(options["organizers"], "organizers",
                                    [_PHONE_COLUMNS])
                          if options["organizers"] else [])
        service_rows = (_read_csv(options["services"], "services",
                                  [_DATE_COLUMNS, _SHELTER_COLUMNS])
                        if options["services"] else [])

        self.counts = {
            "demo_families_removed": 0, "demo_users_removed": 0,
            "volunteers_created": 0, "volunteers_existing": 0,
            "volunteers_duplicate_rows": 0,
            "memberships_created": 0, "memberships_kept_removed": 0,
            "opt_ins_created_unknown": 0,
            "organizers_created": 0, "organizers_existing": 0,
            "organizers_duplicate_rows": 0,
            "organizer_supervisor_grants": 0,
            "organizer_coordinator_grants": 0,
            "services_created": 0, "services_duplicate": 0,
            "service_families_created": 0, "shifts_created": 0,
            "assignments_created": 0, "errors": 0,
        }
        self.errors = []

        with transaction.atomic():
            program = self._program(options["program"])
            self.program = program
            if options["replace_demo"]:
                self._replace_demo()
            self._import_organizers(organizer_rows)
            self._import_volunteers(volunteer_rows)
            self._import_services(service_rows)
            self.counts["errors"] = len(self.errors)
            self._print_summary(program, environment, options["dry_run"])
            if self.errors:
                # Raising inside atomic() rolls the whole run back:
                # a partially imported real list is worse than none.
                raise CommandError(
                    f"import_real_data: {len(self.errors)} row error(s); "
                    "nothing was written. Fix the CSV(s) and re-run.")
            if options["dry_run"]:
                transaction.set_rollback(True)

    # -- setup -----------------------------------------------------

    def _program(self, slug):
        if not slug:
            return get_default_program()
        program = Program.objects.filter(slug=slug).first()
        if program is None:
            raise CommandError(f"No program with slug {slug!r}.")
        return program

    def _print_summary(self, program, environment, dry_run):
        prefix = "DRY RUN (nothing written) " if dry_run else ""
        self.stdout.write(
            f"{prefix}import_real_data program={program.slug} "
            f"environment={environment}")
        for key, value in self.counts.items():
            self.stdout.write(f"  {key}={value}")
        for error in self.errors:
            self.stdout.write(self.style.ERROR(f"  ERROR {error}"))

    def _shelter(self, value, label):
        shelter = (Shelter.objects.filter(program=self.program,
                                          name__iexact=value).first()
                   or Shelter.objects.filter(
                       program=self.program, slug=value.lower()).first())
        if shelter is None:
            raise RowError(f"{label}: unknown shelter {value!r} in program "
                           f"{self.program.slug} (add the shelter first).")
        return shelter

    # -- demo replacement ------------------------------------------

    def _replace_demo(self):
        families = Family.objects.filter(
            Q(is_demo=True) | Q(name__regex=_DEMO_FAMILY_RE))
        member_user_ids = list(FamilyMember.objects.filter(
            family__in=families, user__isnull=False)
            .values_list("user_id", flat=True))
        self.counts["demo_families_removed"] = families.count()
        families.delete()  # members/memberships/records/offers cascade

        candidates = User.objects.filter(
            Q(pk__in=member_user_ids)
            | Q(phone__regex=_DEMO_PHONE_RE.pattern)).exclude(
            Q(is_staff=True) | Q(is_superuser=True))
        # Never delete a login that belongs to a surviving family.
        candidates = candidates.exclude(family_member__isnull=False)
        self.counts["demo_users_removed"] = candidates.count()
        candidates.delete()  # supervisor/coordinator grants cascade

    # -- people ------------------------------------------------------

    def _ensure_membership_and_opt_in(self, family):
        membership, created = ProgramMembership.objects.get_or_create(
            program=self.program, family=family,
            defaults={"status": ProgramMembership.Status.ACTIVE,
                      "joined_via": SOURCE})
        if created:
            self.counts["memberships_created"] += 1
        elif membership.status != ProgramMembership.Status.ACTIVE:
            # A removed membership (e.g. LEAVE opt-out) is never
            # silently resurrected by a re-import.
            self.counts["memberships_kept_removed"] += 1
        # status=None: create an `unknown` opt-in if none exists,
        # never downgrade attested/confirmed/opted_out. Blocked
        # from business messages until the welcome flow.
        _, applied = ensure_opt_in(self.program, family, status=None,
                                   source=SOURCE)
        if applied:
            self.counts["opt_ins_created_unknown"] += 1

    def _apply_shelter_mapping(self, family, shelter):
        mapping, created = ShelterVolunteer.objects.get_or_create(
            shelter=shelter, family=family,
            defaults={"is_active": True, "eligible": True,
                      "preferred": True,
                      "source": ShelterVolunteer.Source.IMPORT})
        if not created and (not mapping.is_active or not mapping.preferred):
            # Reactivate/prefer per the file, but keep a coordinator's
            # eligible=False decision untouched.
            mapping.is_active = True
            mapping.preferred = True
            mapping.save(update_fields=["is_active", "preferred",
                                        "updated_at"])
        if family.preferred_shelter_id is None:
            family.preferred_shelter = shelter
            family.save(update_fields=["preferred_shelter", "updated_at"])

    def _family_by_name(self, name, people=None):
        """Unique family in this program matching a family/member name.

        Multi-person history names split into members, so the first
        person alone may match several families; the full people
        set disambiguates.
        """
        if not name:
            return None
        families = list(Family.objects.filter(
            Q(name__iexact=name) | Q(members__name__iexact=name),
            program_memberships__program=self.program).distinct()
            .prefetch_related("members"))
        if len(families) > 1 and people and len(people) > 1:
            wanted = {normalized_name(person) for person in people}
            exact = [f for f in families
                     if wanted <= {normalized_name(m.name)
                                   for m in f.members.all()}]
            if len(exact) == 1:
                return exact[0]
            if exact:
                families = exact
        if len(families) > 1:
            # Prefer the family named for this person (primary)
            # over families where she is one member among several.
            primary_named = [f for f in families
                             if normalized_name(f.name)
                             == normalized_name(name)
                             or any(m.is_primary and normalized_name(m.name)
                                    == normalized_name(name)
                                    for m in f.members.all())]
            if len(primary_named) == 1:
                return primary_named[0]
            if primary_named:
                with_phone = [f for f in primary_named
                              if any(m.phone for m in f.members.all())]
                if len(with_phone) == 1:
                    return with_phone[0]
                # Exact-name variants from split history: attribute
                # to the earliest such family deterministically;
                # cleanup_names merges name-only variants into the
                # phone family and flags the rest for a human.
                return sorted(primary_named,
                              key=lambda f: f.created_at)[0]
        if len(families) > 1 and people:
            return sorted(families, key=lambda f: f.created_at)[0]
        if len(families) > 1:
            raise RowError(f"name {name!r} matches several families in "
                           "this program; add the phone to disambiguate.")
        return families[0] if families else None

    def _ensure_family(self, *, phone, name, family_name, email="",
                       city="", area="", shelter=None, label,
                       count_created_key):
        """Phone-only family+member, deduped by phone.

        Returns (family, created). Blank name/family_name fall back
        to the phone number itself. Existing records only get blank
        fields filled (and a phone-as-name replaced by a real name);
        real names are never overwritten.
        """
        # Multi-person history names ("A, B, C") become individual
        # family members; family/primary display is the first person.
        people = parse_people(name) or parse_people(family_name)
        display_name = people[0] if people else (name or family_name
                                                 or phone)
        display_family = (family_name if family_name
                          and len(parse_people(family_name)) < 2
                          else display_name)
        family = None
        member = None
        if phone:
            members = list(FamilyMember.objects.filter(phone=phone)
                           .select_related("family")
                           .order_by("created_at")[:5])
            family_ids = {m.family_id for m in members}
            if len(family_ids) > 1:
                raise RowError(
                    f"{label}: phone {mask_phone(phone)} belongs to "
                    "several families; resolve the duplicate in the "
                    "app before importing.")
            if members:
                member, family = members[0], members[0].family
            else:
                # A name-only record (e.g. from a services file with
                # no phone) gains its phone instead of duplicating.
                named = self._family_by_name(display_family, people) \
                    or self._family_by_name(display_name, people)
                if named is not None:
                    primary = (named.members.filter(is_primary=True).first()
                               or named.members.order_by("created_at").first())
                    if primary is not None and not primary.phone:
                        primary.phone = phone
                        if name and primary.name == display_family:
                            primary.name = name
                        primary.save(update_fields=["phone", "name",
                                                    "updated_at"])
                        member, family = primary, named
        elif display_name:
            family = self._family_by_name(display_family, people) \
                or self._family_by_name(display_name, people)
            if family is not None:
                member = (family.members.filter(is_primary=True).first()
                          or family.members.order_by("created_at").first())

        created = family is None
        if created:
            family = Family.objects.create(
                name=display_family, contact_email=email, city=city,
                area=area, preferred_shelter=shelter)
            member = FamilyMember.objects.create(
                family=family, user=None, name=display_name,
                relationship=FamilyMember.Relationship.SELF,
                phone=phone, is_primary=True,
                profile_details_source=SOURCE)
            self.counts[count_created_key] += 1
            for person in people[1:]:
                FamilyMember.objects.create(
                    family=family, user=None, name=person,
                    relationship=FamilyMember.Relationship.OTHER,
                    phone="", is_primary=False,
                    profile_details_source=SOURCE)
        else:
            changed = []
            if phone and family.name == phone and display_family != phone:
                family.name = display_family
                changed.append("name")
            for field, value in (("contact_email", email), ("city", city),
                                 ("area", area)):
                if value and not getattr(family, field):
                    setattr(family, field, value)
                    changed.append(field)
            if changed:
                family.save(update_fields=[*changed, "updated_at"])
            if member is not None and phone and member.name == phone \
                    and display_name != phone:
                member.name = display_name
                member.save(update_fields=["name", "updated_at"])
            existing_names = {normalized_name(n) for n in
                              family.members.values_list("name", flat=True)}
            for person in people:
                if normalized_name(person) not in existing_names:
                    FamilyMember.objects.create(
                        family=family, user=None, name=person,
                        relationship=FamilyMember.Relationship.OTHER,
                        phone="", is_primary=False,
                        profile_details_source=SOURCE)
                    existing_names.add(normalized_name(person))

        self._ensure_membership_and_opt_in(family)
        if shelter is not None:
            self._apply_shelter_mapping(family, shelter)
        return family, created

    # -- organizers --------------------------------------------------

    def _import_organizers(self, rows):
        shelters = list(Shelter.objects.filter(program=self.program))
        seen = set()
        for index, row in enumerate(rows, start=2):  # +1 for the header
            label = f"organizers row {index}"
            try:
                phone = _valid_phone(_pick(row, _PHONE_COLUMNS), label)
                if phone in seen:
                    self.counts["organizers_duplicate_rows"] += 1
                    continue
                seen.add(phone)
                name = _pick(row, _NAME_COLUMNS) or phone
                user, created = User.objects.get_or_create(
                    phone=phone, defaults={"name": name})
                if created:
                    self.counts["organizers_created"] += 1
                else:
                    self.counts["organizers_existing"] += 1
                    if name != phone and (not user.name
                                          or user.name == phone):
                        user.name = name
                        user.save(update_fields=["name", "updated_at"])
                # Both backend roles: supervisor (all shelters +
                # setup) and coordinator of every shelter, presented
                # as one Organizer level.
                grant, grant_created = ProgramSupervisor.objects.get_or_create(
                    program=self.program, user=user,
                    defaults={"is_active": True})
                if grant_created or not grant.is_active:
                    if not grant.is_active:
                        grant.is_active = True
                        grant.save(update_fields=["is_active", "updated_at"])
                    self.counts["organizer_supervisor_grants"] += 1
                for shelter in shelters:
                    assignment, assignment_created = \
                        CoordinatorAssignment.objects.get_or_create(
                            user=user, shelter=shelter,
                            defaults={"is_active": True})
                    if assignment_created or not assignment.is_active:
                        if not assignment.is_active:
                            assignment.is_active = True
                            assignment.save(update_fields=["is_active",
                                                           "updated_at"])
                        self.counts["organizer_coordinator_grants"] += 1
            except RowError as exc:
                self.errors.append(str(exc))

    # -- volunteers ----------------------------------------------------

    def _import_volunteers(self, rows):
        seen = set()
        for index, row in enumerate(rows, start=2):
            label = f"volunteers row {index}"
            try:
                phone = _valid_phone(_pick(row, _PHONE_COLUMNS), label)
                if phone in seen:
                    self.counts["volunteers_duplicate_rows"] += 1
                    continue
                seen.add(phone)
                email = _pick(row, _EMAIL_COLUMNS)
                if email:
                    try:
                        validate_email(email)
                    except ValidationError:
                        raise RowError(f"{label}: email is not valid.") \
                            from None
                shelter_value = _pick(row, _SHELTER_COLUMNS)
                shelter = (self._shelter(shelter_value, label)
                           if shelter_value else None)
                _, created = self._ensure_family(
                    phone=phone, name=_pick(row, _NAME_COLUMNS),
                    family_name=_pick(row, _FAMILY_COLUMNS), email=email,
                    city=row.get("city", ""), area=row.get("area", ""),
                    shelter=shelter, label=label,
                    count_created_key="volunteers_created")
                if not created:
                    self.counts["volunteers_existing"] += 1
            except RowError as exc:
                self.errors.append(str(exc))

    # -- services --------------------------------------------------------

    def _import_services(self, rows):
        today = timezone.localdate()
        for index, row in enumerate(rows, start=2):
            label = f"services row {index}"
            try:
                service_date = _parse_date(_pick(row, _DATE_COLUMNS), label)
                shelter = self._shelter(_pick(row, _SHELTER_COLUMNS), label)
                raw_phone = _pick(row, _PHONE_COLUMNS)
                phone = _valid_phone(raw_phone, label) if raw_phone else ""
                name = _pick(row, _NAME_COLUMNS)
                family_name = _pick(row, _FAMILY_COLUMNS)
                if not phone and not name and not family_name:
                    raise RowError(f"{label}: a phone or a name is required.")
                meals_raw = _pick(row, _MEALS_COLUMNS)
                if meals_raw:
                    try:
                        meals = int(float(meals_raw))
                    except ValueError:
                        raise RowError(
                            f"{label}: meals {meals_raw!r} is not a number."
                        ) from None
                    if meals < 0:
                        raise RowError(f"{label}: meals cannot be negative.")
                else:
                    meals = shelter.meals_needed

                family = self._service_family(
                    phone=phone, name=name, family_name=family_name,
                    label=label)

                # Dedupe by family + date + shelter, whatever kind or
                # source recorded it first.
                if ServiceRecord.objects.filter(
                        family=family, shelter=shelter,
                        service_date=service_date).exists():
                    self.counts["services_duplicate"] += 1
                    continue

                shift, shift_created = Shift.objects.get_or_create(
                    shelter=shelter, date=service_date,
                    defaults={
                        "meals_needed": shelter.meals_needed,
                        "status": (Shift.Status.COMPLETED
                                   if service_date <= today
                                   else Shift.Status.ASSIGNED),
                        "notes": f"Imported past service ({SOURCE}).",
                    })
                if shift_created:
                    self.counts["shifts_created"] += 1
                elif service_date <= today \
                        and shift.status == Shift.Status.OPEN:
                    shift.status = Shift.Status.COMPLETED
                    shift.save(update_fields=["status", "updated_at"])

                offer = (ShiftOffer.objects.filter(shift=shift, family=family)
                         .order_by("created_at").first())
                if offer is None:
                    # Completed, so several families can hold an
                    # assignment for the same shelter+date without
                    # tripping the one-accepted-family constraint.
                    ShiftOffer.objects.create(
                        shift=shift, family=family,
                        role=ShiftOffer.Role.COOK_DELIVERY,
                        status=ShiftOffer.Status.COMPLETED,
                        responded_at=timezone.now())
                    self.counts["assignments_created"] += 1
                elif service_date <= today and offer.status in (
                        ShiftOffer.Status.OFFERED,
                        ShiftOffer.Status.ACCEPTED):
                    offer.status = ShiftOffer.Status.COMPLETED
                    offer.responded_at = offer.responded_at or timezone.now()
                    offer.save(update_fields=["status", "responded_at",
                                              "updated_at"])

                ServiceRecord.objects.create(
                    family=family, shelter=shelter, shift=shift,
                    service_date=service_date,
                    kind=ServiceRecord.Kind.IMPORTED,
                    meals_served=meals, verified=True, source=SOURCE)
                self.counts["services_created"] += 1
            except RowError as exc:
                self.errors.append(str(exc))

    def _service_family(self, *, phone, name, family_name, label):
        """Resolve a service row's family by phone, then by name."""
        if phone:
            members = list(FamilyMember.objects.filter(phone=phone)
                           .select_related("family")
                           .order_by("created_at")[:5])
            if len({m.family_id for m in members}) > 1:
                raise RowError(
                    f"{label}: phone {mask_phone(phone)} belongs to "
                    "several families; resolve the duplicate in the "
                    "app before importing.")
            if members:
                family = members[0].family
                self._ensure_membership_and_opt_in(family)
                return family
            people = parse_people(name) or parse_people(family_name)
            named = self._family_by_name(
                people[0] if people else (family_name or name), people) \
                or self._family_by_name(name, people)
            if named is not None:
                primary = (named.members.filter(is_primary=True).first()
                           or named.members.order_by("created_at").first())
                if primary is not None and primary.phone \
                        and primary.phone != phone:
                    raise RowError(
                        f"{label}: phone {mask_phone(phone)} does not "
                        "match the named family's phone; fix the row "
                        "instead of splitting its history.")
                if primary is not None and not primary.phone:
                    primary.phone = phone
                    primary.save(update_fields=["phone", "updated_at"])
                self._ensure_membership_and_opt_in(named)
                return named
        family, _ = self._ensure_family(
            phone=phone, name=name, family_name=family_name, label=label,
            count_created_key="service_families_created")
        return family
