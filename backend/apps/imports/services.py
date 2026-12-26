"""Past-meals import: parse CSV/JSON rows, match, dedupe, flag conflicts.

Expected columns (header row, case-insensitive): date, shelter, family,
phone (optional), meals (optional). A row is:
- duplicate: same family+shelter+date already a ServiceRecord, or repeated
  earlier in the same batch;
- conflict: family/shelter not found, unparseable date, or the phone in the
  sheet belongs to a different family than the name matches;
- matched: ready; nothing is written to ServiceRecord until a coordinator
  approves the batch.
"""
import csv
import io
from datetime import datetime

from apps.core.utils import normalize_phone
from apps.families.models import Family, FamilyMember
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord

from .models import ImportBatch, ImportRecord


def parse_rows(file_obj=None, rows=None, filename=""):
    if rows is not None:
        return [dict(r) for r in rows]
    text = file_obj.read()
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            for row in reader]


def _parse_date(value):
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d-%m-%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except (ValueError, AttributeError):
            continue
    return None


def create_import(user, rows, filename="", program=None):
    if program is None:
        from apps.programs.models import get_default_program

        program = get_default_program()
    batch = ImportBatch.objects.create(uploaded_by=user, filename=filename,
                                       total_rows=len(rows), program=program)
    seen = set()
    counts = {"matched": 0, "duplicate": 0, "conflict": 0}
    for i, raw in enumerate(rows, start=1):
        row = {(k or "").strip().lower(): v for k, v in raw.items()}
        service_date = _parse_date(row.get("date") or row.get("service_date"))
        shelter_name = str(row.get("shelter") or "").strip()
        family_name = str(row.get("family") or row.get("family_name") or "").strip()
        phone = normalize_phone(row.get("phone") or "")
        # Matching is program-scoped: same shelter/family names in
        # other programs never match this import.
        shelter = Shelter.objects.filter(
            program=program, name__iexact=shelter_name).first()
        family = Family.objects.filter(
            name__iexact=family_name,
            program_memberships__program=program,
            program_memberships__status="active").first() or \
            Family.objects.filter(name__iexact=family_name).exclude(
                program_memberships__status="active").first()
        status, message = ImportRecord.Status.MATCHED, ""
        if service_date is None:
            status, message = ImportRecord.Status.CONFLICT, "Unparseable or missing date"
        elif shelter is None:
            status, message = ImportRecord.Status.CONFLICT, f"Unknown shelter '{shelter_name}'"
        elif family is None:
            status, message = ImportRecord.Status.CONFLICT, f"Unknown family '{family_name}'"
        elif phone:
            owner = FamilyMember.objects.filter(phone=phone).select_related("family").first()
            if owner and owner.family_id != family.id:
                status = ImportRecord.Status.CONFLICT
                message = "Phone belongs to a different family than the name matches"
        if status == ImportRecord.Status.MATCHED:
            key = (str(family.id), str(shelter.id), service_date.isoformat())
            exists = ServiceRecord.objects.filter(
                family=family, shelter=shelter, service_date=service_date).exists()
            if key in seen or exists:
                status, message = ImportRecord.Status.DUPLICATE, "Already recorded"
            seen.add(key)
        counts[status] = counts.get(status, 0) + 1
        ImportRecord.objects.create(
            batch=batch, row_number=i, raw_data={k: str(v) for k, v in row.items()},
            service_date=service_date, shelter_name=shelter_name, family_name=family_name,
            status=status, matched_family=family, matched_shelter=shelter, message=message)
    batch.matched_rows = counts.get("matched", 0)
    batch.duplicate_rows = counts.get("duplicate", 0)
    batch.conflict_rows = counts.get("conflict", 0)
    batch.status = ImportBatch.Status.PREVIEWED
    batch.save()
    return batch


def approve_import(batch):
    """Coordinator approval: matched rows become verified ServiceRecords."""
    imported = 0
    for record in batch.records.filter(status=ImportRecord.Status.MATCHED):
        meals = 0
        try:
            meals = int(float(record.raw_data.get("meals") or 0))
        except ValueError:
            meals = 0
        # One credit per family+shelter+date (issue #13): service
        # already recorded in-app is not credited a second time by
        # a later import approval.
        already = ServiceRecord.objects.filter(
            family=record.matched_family, shelter=record.matched_shelter,
            service_date=record.service_date).exists()
        created = False
        if not already:
            _, created = ServiceRecord.objects.get_or_create(
                family=record.matched_family,
                shelter=record.matched_shelter,
                service_date=record.service_date,
                kind=ServiceRecord.Kind.IMPORTED,
                defaults={"meals_served": meals, "source": "import"})
        record.status = (ImportRecord.Status.IMPORTED if created
                         else ImportRecord.Status.DUPLICATE)
        record.save(update_fields=["status", "updated_at"])
        imported += int(created)
    batch.imported_rows = imported
    batch.status = ImportBatch.Status.APPROVED
    batch.save(update_fields=["imported_rows", "status", "updated_at"])
    return batch
