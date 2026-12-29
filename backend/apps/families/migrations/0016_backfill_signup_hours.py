from django.db import migrations
from django.utils import timezone


def backfill(apps, schema_editor):
    ServiceRecord = apps.get_model("shifts", "ServiceRecord")
    FamilyMember = apps.get_model("families", "FamilyMember")
    VolunteerHours = apps.get_model("families", "VolunteerHours")
    records = ServiceRecord.objects.filter(
        verified=True, shift__isnull=False,
        service_date__lte=timezone.localdate(),
    ).select_related("shift__shelter", "shift__primary_shift__shelter")
    for record in records.iterator():
        shift = record.shift.primary_shift or record.shift
        for member in FamilyMember.objects.filter(family_id=record.family_id):
            VolunteerHours.objects.get_or_create(
                member=member, shift=shift, defaults={
                    "date": shift.date, "hours": 3,
                    "description": f"Signup: {shift.shelter.name}"[:200],
                    "status": "approved"})


class Migration(migrations.Migration):
    dependencies = [
        ("families", "0015_alter_volunteerhours_options_volunteerhours_shift_and_more"),
        ("shifts", "0024_thank_you_post_editor"),
    ]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
