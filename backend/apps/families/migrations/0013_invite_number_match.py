from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("families", "0012_invite_phone_hash_minor_mark"),
    ]

    operations = [
        migrations.AddField(
            model_name="onboardingstate",
            name="context_matched_by",
            field=models.CharField(blank=True, max_length=10),
        ),
        migrations.AddIndex(
            model_name="familyinvite",
            index=models.Index(
                fields=["invited_phone_hash", "expires_at"],
                name="family_invite_phone_hash_idx"),
        ),
    ]
