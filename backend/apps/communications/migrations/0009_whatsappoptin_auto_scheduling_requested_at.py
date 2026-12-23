"""Family auto-scheduling request awaiting a main shelter."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("communications",
         "0008_whatsappoptin_auto_scheduling_enabled"),
    ]

    operations = [
        migrations.AddField(
            model_name="whatsappoptin",
            name="auto_scheduling_requested_at",
            field=models.DateTimeField(blank=True, db_index=True,
                                       null=True),
        ),
    ]
