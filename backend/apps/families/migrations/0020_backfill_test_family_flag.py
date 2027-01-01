"""Backfill Family.is_demo for existing test families (#245).

Rule only, never name guessing: a family is flagged when it holds at
least one phone and every phone is fictional (NANP 555-01XX, or the
seed +1 555-010-xxxx range) -- the same definition test_family_ids()
uses for invite candidates. A real family with a test-looking name
and a real phone stays visible; a listed test number such as
+1 555-555-5555 is NOT fictional here (a real family can be on the
organizer test list) and is left for the organizer flip.
"""
import re

from django.db import migrations


def _is_fictional_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 10:
        digits = "1" + digits
    return bool(re.fullmatch(r"1\d{3}55501\d{2}", digits)
                or re.fullmatch(r"1555010\d{4}", digits))


def backfill(apps, schema_editor):
    Family = apps.get_model("families", "Family")
    FamilyMember = apps.get_model("families", "FamilyMember")
    TestFamilyFlagAudit = apps.get_model(
        "families", "TestFamilyFlagAudit")
    phones = {}
    for family_id, phone in (FamilyMember.objects.exclude(phone="")
                             .values_list("family_id", "phone")):
        phones.setdefault(family_id, []).append(phone)
    flag_ids = [
        family_id for family_id, family_phones in phones.items()
        if family_phones
        and all(_is_fictional_phone(p) for p in family_phones)]
    flagged = Family.objects.filter(
        pk__in=flag_ids, is_demo=False)
    audit = [TestFamilyFlagAudit(
        family_id=family_id, is_demo=True, source="backfill")
        for family_id in flagged.values_list("pk", flat=True)]
    flagged.update(is_demo=True)
    TestFamilyFlagAudit.objects.bulk_create(audit)


class Migration(migrations.Migration):

    dependencies = [
        ("families", "0019_testfamilyflagaudit"),
    ]

    operations = [
        # Irreversible on purpose: unflagging on rollback would
        # re-expose test families; the organizer flip is the undo.
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
