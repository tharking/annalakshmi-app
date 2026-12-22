from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_volunteerclaimevent"),
    ]

    operations = [
        migrations.AlterField(
            model_name="volunteerclaimconflict",
            name="kind",
            field=models.CharField(
                choices=[
                    ("already_claimed", "Record claimed by another login"),
                    ("ambiguous_multiple", "Several records share the phone"),
                    ("already_has_family", "User already in another family"),
                    ("minor_record", "Record belongs to a child under 18"),
                ],
                max_length=30,
            ),
        ),
    ]
