"""Issue #70: cooking parties carry no city/area (copied from
the host family, which no longer has them). The party address
and shelter city/area are unaffected."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("shifts", "0014_photo_uuid_name"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="cookingparty",
            name="area",
        ),
        migrations.RemoveField(
            model_name="cookingparty",
            name="city",
        ),
    ]
