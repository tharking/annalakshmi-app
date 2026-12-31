from django.db import migrations, models


def backfill_sources(apps, schema_editor):
    Shift = apps.get_model("shifts", "Shift")
    # Legacy auto-cancels carry cancel_reason; label them app actions.
    Shift.objects.filter(cancel_reason__gt="").update(
        cancellation_source="app")


class Migration(migrations.Migration):
    dependencies = [("shifts", "0026_shift_supply_list")]
    operations = [
        migrations.AddField(
            model_name="shift", name="completion_source",
            field=models.CharField(
                blank=True, max_length=20,
                choices=[("host", "Completed by host"),
                         ("organizer", "Completed by organizer"),
                         ("app", "Auto-completed by app")])),
        migrations.AddField(
            model_name="shift", name="completion_at",
            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(
            model_name="shift", name="cancellation_source",
            field=models.CharField(
                blank=True, max_length=20,
                choices=[("app", "Auto-cancelled by app"),
                         ("organizer", "Cancelled by organizer"),
                         ("host", "Host withdrew")])),
        migrations.AlterField(
            model_name="supplyclaim", name="status",
            field=models.CharField(
                choices=[("claimed", "Claimed"),
                         ("brought", "Brought"),
                         ("released", "Released"),
                         ("closed_host_provided",
                          "Closed — host provided")],
                db_index=True, default="claimed", max_length=20)),
        migrations.RunPython(backfill_sources,
                             migrations.RunPython.noop),
    ]
