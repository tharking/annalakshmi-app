from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("programs", "0011_blocked_numbers_access_audit")]
    operations = [
        migrations.AddField(
            model_name="program",
            name="beta_allowlist_phone_numbers",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AlterField(
            model_name="programaccessauditlog",
            name="action",
            field=models.CharField(
                choices=[
                    ("organizer_added", "Organizer added"),
                    ("organizer_removed", "Organizer removed"),
                    ("number_blocked", "Number blocked"),
                    ("number_unblocked", "Number unblocked"),
                    ("beta_added", "Beta invite added"),
                    ("beta_removed", "Beta invite removed"),
                ],
                max_length=30),
        ),
    ]
