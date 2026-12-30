from django.db import migrations, models
import django.db.models.deletion


def backfill(apps, schema_editor):
    ServiceRecord = apps.get_model("shifts", "ServiceRecord")
    FamilyMember = apps.get_model("families", "FamilyMember")
    VolunteerHours = apps.get_model("families", "VolunteerHours")
    seen = set()
    records = ServiceRecord.objects.filter(
        verified=True, shift__isnull=True).select_related("shelter")
    for record in records.order_by("service_date", "created_at"):
        key = (record.family_id, record.service_date, record.shelter_id)
        if key in seen:
            continue
        seen.add(key)
        name = record.shelter.name if record.shelter else "Past service"
        for member in FamilyMember.objects.filter(family_id=record.family_id):
            VolunteerHours.objects.get_or_create(
                member=member, service_record=record, defaults={
                    "date": record.service_date, "hours": 3,
                    "description": f"Past service: {name}"[:200],
                    "status": "approved"})


def flush_pending_triggers(apps, schema_editor):
    # Backfill inserts queue deferred FK trigger events on Postgres.
    # Django creates the service_record FK index as deferred SQL at the
    # end of this migration, and CREATE INDEX fails with ObjectInUse
    # ("pending trigger events") unless they are flushed first.
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):
    dependencies = [("families", "0015_backfill_signup_hours"),
                    ("shifts", "0026_shift_supply_list")]
    operations = [
        migrations.AddField(
            model_name="volunteerhours", name="service_record",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+", to="shifts.servicerecord")),
        migrations.AddConstraint(
            model_name="volunteerhours",
            constraint=models.UniqueConstraint(
                condition=models.Q(service_record__isnull=False),
                fields=("member", "service_record"),
                name="uniq_volunteer_hours_per_member_imported")),
        migrations.RunPython(backfill, migrations.RunPython.noop),
        migrations.RunPython(
            flush_pending_triggers, migrations.RunPython.noop),
    ]
