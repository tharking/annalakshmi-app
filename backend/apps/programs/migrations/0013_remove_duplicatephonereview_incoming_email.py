"""Issue #70: duplicate-phone reviews no longer store an
incoming contact email (families carry no contact email)."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("programs", "0012_program_beta_allowlist"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="duplicatephonereview",
            name="incoming_email",
        ),
    ]
