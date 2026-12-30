from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0024_thank_you_post_editor")]

    operations = [
        migrations.AddField(
            model_name="shiftoffer", name="meals_pledged",
            field=models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField(
            model_name="shiftoffer", name="people_attending",
            field=models.PositiveIntegerField(blank=True, null=True)),
    ]
