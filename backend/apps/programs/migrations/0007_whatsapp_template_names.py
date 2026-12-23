from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("programs", "0006_meta_connect_session")]
    operations = [
        migrations.AddField(
            model_name="programchannelconfig",
            name="whatsapp_service_completed_template",
            field=models.CharField(blank=True, max_length=120)),
        migrations.AddField(
            model_name="programchannelconfig",
            name="whatsapp_replacement_template",
            field=models.CharField(blank=True, max_length=120)),
        migrations.AddField(
            model_name="programchannelconfig",
            name="whatsapp_party_join_template",
            field=models.CharField(blank=True, max_length=120)),
    ]
