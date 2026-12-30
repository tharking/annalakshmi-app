from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shifts", "0024_thank_you_post_editor")]
    operations = [migrations.AddField(model_name="replacementrequest", name="candidate_family_ids", field=models.JSONField(blank=True, default=list))]
