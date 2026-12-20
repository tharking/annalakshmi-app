"""Backfill pre-program rows into the default Sewa Annalakshmi program.

Existing shelters already received the default program via the FK
default in shelters 0002. This fills the nullable program FKs added
elsewhere and gives every existing family a membership in the
default program, so single-program behavior is unchanged.
"""
from django.db import migrations


def backfill(apps, schema_editor):
    Program = apps.get_model("programs", "Program")
    ProgramMembership = apps.get_model("programs", "ProgramMembership")
    Family = apps.get_model("families", "Family")
    CookingParty = apps.get_model("shifts", "CookingParty")
    WaitlistEntry = apps.get_model("shifts", "WaitlistEntry")
    RecognitionPost = apps.get_model("recognition", "RecognitionPost")
    ImportBatch = apps.get_model("imports", "ImportBatch")

    program, _ = Program.objects.get_or_create(
        slug="sewa-annalakshmi",
        defaults={"name": "Sewa Annalakshmi", "brand_name": "Annalakshmi",
                  "tagline": "Together We Serve Better",
                  "city": "Seattle", "region": "Puget Sound",
                  "is_default": True})
    if not program.is_default:
        program.is_default = True
        program.save(update_fields=["is_default"])

    for family in Family.objects.all():
        ProgramMembership.objects.get_or_create(
            program=program, family=family,
            defaults={"joined_via": "migration"})
    for party in CookingParty.objects.filter(program__isnull=True):
        party.program_id = (party.shift.shelter.program_id
                            if party.shift_id else program.id)
        party.save(update_fields=["program"])
    for entry in WaitlistEntry.objects.filter(program__isnull=True):
        entry.program_id = (entry.shelter.program_id
                            if entry.shelter_id else program.id)
        entry.save(update_fields=["program"])
    for post in RecognitionPost.objects.filter(program__isnull=True):
        post.program_id = (post.shelter.program_id
                           if post.shelter_id else program.id)
        post.save(update_fields=["program"])
    ImportBatch.objects.filter(program__isnull=True).update(program=program)


class Migration(migrations.Migration):
    dependencies = [
        ("programs", "0001_initial"),
        ("shelters", "0002_alter_shelter_options_shelter_program_and_more"),
        ("shifts", "0002_cookingparty_program_waitlistentry_program"),
        ("recognition", "0002_recognitionpost_program"),
        ("imports", "0002_importbatch_program"),
        ("families", "0001_initial"),
    ]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
