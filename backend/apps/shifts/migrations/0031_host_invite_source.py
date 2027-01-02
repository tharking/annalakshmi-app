from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0030_host_plan")]
    operations = [
        migrations.AlterField(
            model_name="shiftoffer", name="source",
            field=models.CharField(
                choices=[("manual", "Manual signup"),
                         ("organizer", "Organizer invite"),
                         ("auto", "Volunteer invitation"),
                         ("link", "Invite link"),
                         ("host", "Host invite"),
                         ("unknown", "Unknown (before invite engine)")],
                db_index=True, default="unknown", max_length=20)),
    ]
