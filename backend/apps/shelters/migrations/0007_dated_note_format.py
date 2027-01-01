"""Rewrite saved dated notes as "[date kind] text", the format
new ones use. Only the bracketed part changes."""
import re

from django.db import migrations

DATED = re.compile(
    r"^(\[\d{4}-\d{2}-\d{2} (?:unlinked|host_cancel|no_show|shelter_closure"
    r"|undo_auto_completion)) by [^\]\n]*\]", re.MULTILINE)


def rewrite(apps, schema_editor):
    for app, name in (("shelters", "Shelter"), ("shifts", "Shift")):
        model = apps.get_model(app, name)
        for row in model.objects.filter(
                notes__contains=" by ").only("notes").iterator():
            notes = DATED.sub(r"\1]", row.notes)
            if notes != row.notes:
                model.objects.filter(pk=row.pk).update(notes=notes)


class Migration(migrations.Migration):

    dependencies = [
        ("shelters", "0006_shelter_dropoff_instructions"),
        ("shifts", "0028_alter_shiftoffer_source"),
    ]

    operations = [migrations.RunPython(rewrite, migrations.RunPython.noop)]
