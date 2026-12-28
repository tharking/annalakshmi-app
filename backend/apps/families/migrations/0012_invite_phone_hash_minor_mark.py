import hashlib
import re
from datetime import timedelta

from django.db import migrations, models


def _normalize(raw):
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10:
        digits = "1" + digits
    return "+" + digits if digits else ""


def hash_invited_phones(apps, schema_editor):
    FamilyInvite = apps.get_model("families", "FamilyInvite")
    for invite in FamilyInvite.objects.all():
        changed = []
        if invite.invited_phone and not invite.invited_phone_hash:
            normalized = _normalize(invite.invited_phone)
            invite.invited_phone_hash = hashlib.sha256(
                f"annalakshmi-invite:{normalized}".encode()).hexdigest()
            invite.invited_phone = ""
            changed += ["invited_phone_hash", "invited_phone"]
        # Kamal, Dec 27 2026: invite expiry is 1 year. Extend live
        # invites issued under the old 7-day rule.
        if invite.redeemed_at is None and invite.revoked_at is None:
            one_year = invite.created_at + timedelta(days=365)
            if invite.expires_at < one_year:
                invite.expires_at = one_year
                changed.append("expires_at")
        if changed:
            invite.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [
        ("families", "0011_onboarding_join_family"),
    ]

    operations = [
        migrations.AddField(
            model_name="familyinvite",
            name="invited_phone_hash",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="familyjoinrequest",
            name="marked_minor",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(hash_invited_phones,
                             migrations.RunPython.noop),
    ]
