from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0026_shift_supply_list")]

    operations = [
        migrations.AddField(
            model_name="shiftoffer", name="meals_pledged",
            field=models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField(
            model_name="shiftoffer", name="people_attending",
            field=models.PositiveIntegerField(blank=True, null=True)),
    ]
