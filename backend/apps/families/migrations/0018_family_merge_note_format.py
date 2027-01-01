"""Remove actor phone numbers from saved family merge notes.

New merge notes carry no phone (actor is logged by user id); this
rewrites notes saved in the old "... into this family by +1...."
format. Only that exact merge-note suffix changes.
"""
import re

from django.db import migrations

MERGE_NOTE = re.compile(
    r"^(Merged family .* into this family) by \+\d+\.$", re.MULTILINE)


def rewrite(apps, schema_editor):
    family = apps.get_model("families", "Family")
    for row in family.objects.filter(
            notes__contains="Merged family").only("notes").iterator():
        notes = MERGE_NOTE.sub(r"\1.", row.notes)
        if notes != row.notes:
            family.objects.filter(pk=row.pk).update(notes=notes)


class Migration(migrations.Migration):

    dependencies = [
        ("families", "0017_alter_consent_kind"),
    ]

    operations = [migrations.RunPython(rewrite, migrations.RunPython.noop)]
