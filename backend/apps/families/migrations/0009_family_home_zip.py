from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('families', '0008_family_payment_display_name_family_paypal_handle_and_more'),
    ]
    operations = [
        migrations.AddField(
            model_name='family',
            name='home_zip',
            field=models.CharField(blank=True, max_length=5),
        ),
    ]
