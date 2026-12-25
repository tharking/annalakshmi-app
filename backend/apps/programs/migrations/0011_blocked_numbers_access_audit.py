from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("programs", "0010_programchannelconfig_whatsapp_family_join_request_template"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name="program", name="blocked_phone_numbers",
            field=models.JSONField(blank=True, default=list)),
        migrations.CreateModel(
            name="ProgramAccessAuditLog",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("action", models.CharField(choices=[
                    ("organizer_added", "Organizer added"),
                    ("organizer_removed", "Organizer removed"),
                    ("number_blocked", "Number blocked"),
                    ("number_unblocked", "Number unblocked")], max_length=30)),
                ("phone", models.CharField(max_length=20)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="program_access_changes", to=settings.AUTH_USER_MODEL)),
                ("program", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="access_audit", to="programs.program")),
            ],
            options={"ordering": ["-created_at"]}),
        migrations.AddIndex(
            model_name="programaccessauditlog",
            index=models.Index(fields=["program", "-created_at"], name="prog_access_audit_idx")),
    ]
