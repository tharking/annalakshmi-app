from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("communications", "0015_appnotification_dedupe_key_and_more")]

    operations = [
        migrations.AddField(
            model_name="appnotificationpreference", name="signup_alerts",
            field=models.BooleanField(default=False)),
    ]
