from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0025_replacement_candidates")]
    operations = [migrations.AddField(model_name="shift", name="supply_list", field=models.JSONField(blank=True, default=list))]
