"""Issue #70: families carry no contact email or city/area.
Columns dropped outright (full removal, no deprecation window).
Shelter city/area and Program city are unaffected."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("families", "0006_privacy_optouts_remove_dob"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="family",
            name="area",
        ),
        migrations.RemoveField(
            model_name="family",
            name="city",
        ),
        migrations.RemoveField(
            model_name="family",
            name="contact_email",
        ),
    ]
