from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0022_cook_together_fold_contributor")]
    operations = [
        migrations.AddField(
            model_name="shift", name="cancel_reason",
            field=models.CharField(
                blank=True,
                choices=[("no_host_found", "No host found"),
                         ("no_delivery_found", "No delivery found")],
                max_length=30)),
        migrations.AddField(
            model_name="shift", name="cancelled_at",
            field=models.DateTimeField(blank=True, null=True)),
    ]
