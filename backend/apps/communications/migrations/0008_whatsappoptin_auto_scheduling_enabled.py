"""Auto-scheduling off by default (Kamal, Dec 22 2026).

Adds the explicit organizer-enabled flag (default False). Existing
rows stay off unless the latest scheduling audit event shows an
organizer (supervisor_record) explicitly switched the family to
auto and they have not opted out since; the old default
(opted_out=False with no organizer action) must not read as "on".
"""
from django.db import migrations, models


def enable_only_organizer_switched_on(apps, schema_editor):
    WhatsAppOptIn = apps.get_model("communications", "WhatsAppOptIn")
    WhatsAppOptInEvent = apps.get_model(
        "communications", "WhatsAppOptInEvent")
    for record in WhatsAppOptIn.objects.filter(
            auto_scheduling_opted_out=False).iterator():
        latest = (WhatsAppOptInEvent.objects.filter(
            opt_in=record, kind="scheduling")
            .order_by("-created_at").first())
        if (latest is not None and latest.to_status == "auto"
                and latest.source == "supervisor_record"):
            record.auto_scheduling_enabled = True
            record.save(update_fields=["auto_scheduling_enabled"])


class Migration(migrations.Migration):

    dependencies = [
        ("communications",
         "0007_whatsappsendbatch_block_report_threshold_count_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="whatsappoptin",
            name="auto_scheduling_enabled",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.RunPython(enable_only_organizer_switched_on,
                             migrations.RunPython.noop),
    ]
