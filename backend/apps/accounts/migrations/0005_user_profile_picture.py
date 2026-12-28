from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_minor_claim_conflict_kind")]
    operations = [
        migrations.AddField(
            model_name="user",
            name="profile_picture",
            field=models.ImageField(
                blank=True, null=True,
                upload_to="profile-pictures/%Y/%m/"),
        ),
    ]
