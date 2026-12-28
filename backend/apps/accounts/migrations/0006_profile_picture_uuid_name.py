from django.db import migrations, models

import apps.accounts.models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0005_user_profile_picture")]
    operations = [migrations.AlterField(
        model_name="user", name="profile_picture",
        field=models.ImageField(
            blank=True, null=True,
            upload_to=apps.accounts.models.profile_picture_upload_to))]
