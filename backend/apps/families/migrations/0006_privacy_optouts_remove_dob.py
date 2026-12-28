"""Privacy flip (Kamal, Dec 25, 2026): DOB/birthday/photo setting
removed; privacy choices are two opt-outs (hide_phone, no_tagging),
both OFF by default for everyone. Stored consent rows are dummy
data at this stage and are reset. DOB columns stay one release
(unread); is_minor_override is backfilled from stored DOB first so
no DOB-derived minor becomes an adult."""
from datetime import date

from django.db import migrations, models


def forwards(apps, schema_editor):
    FamilyMember = apps.get_model("families", "FamilyMember")
    Consent = apps.get_model("families", "Consent")
    today = date.today()
    for member in FamilyMember.objects.exclude(
            date_of_birth__isnull=True).iterator():
        dob = member.date_of_birth
        age = today.year - dob.year - (
            (today.month, today.day) < (dob.month, dob.day))
        if age < 18 and not member.is_minor_override:
            member.is_minor_override = True
            member.save(update_fields=["is_minor_override"])
    Consent.objects.all().delete()


def backwards(apps, schema_editor):
    # Consent reset and minor backfill are not reversed (dummy data;
    # backfilled minor flag is protective). Choices revert below.
    pass


class Migration(migrations.Migration):
    dependencies = [("families", "0005_familyjoinrequest")]
    operations = [
        migrations.RunPython(forwards, backwards),
        migrations.AlterField(
            model_name="consent", name="kind",
            field=models.CharField(
                choices=[
                    ("hide_phone",
                     "Hide my number from other volunteers in my Signups"),
                    ("no_tagging", "Do not tag me in thank-you posts"),
                ], max_length=30)),
        migrations.AlterField(
            model_name="familymember", name="is_minor_override",
            field=models.BooleanField(
                blank=True,
                help_text="True for a child under 18 (kept private).",
                null=True)),
    ]
