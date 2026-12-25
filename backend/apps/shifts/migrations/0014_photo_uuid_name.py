from django.db import migrations, models

import apps.shifts.models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0013_supply_checks_default_recipes")]
    operations = [migrations.AlterField(
        model_name="photo", name="image",
        field=models.ImageField(
            blank=True, null=True,
            upload_to=apps.shifts.models.photo_upload_to))]
