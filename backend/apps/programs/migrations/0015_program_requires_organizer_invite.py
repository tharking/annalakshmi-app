from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("programs",
         "0014_remove_program_auto_confirmation_wait_days_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="program",
            name="requires_organizer_invite",
            field=models.BooleanField(default=False),
        ),
    ]
