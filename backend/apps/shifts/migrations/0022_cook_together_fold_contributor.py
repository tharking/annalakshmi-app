"""Fold cook-together into contributor (Kamal, Dec 28 2026).

Legacy accepted cook-together guests become contributor team
members on the party's Signup (unlimited contributors; no guest
cap). Pending asks close. Party-only rows have no Signup to join,
so they close too (pre-production, mostly test data). Photos move
to the Signup FK. Feed party_joined cards become contributor_joined.
"""
from django.db import migrations
from django.utils import timezone


def fold(apps, schema_editor):
    CookingParty = apps.get_model("shifts", "CookingParty")
    JoinRequest = apps.get_model("shifts", "JoinRequest")
    Shift = apps.get_model("shifts", "Shift")
    ShiftOffer = apps.get_model("shifts", "ShiftOffer")
    Photo = apps.get_model("shifts", "Photo")
    FeedEvent = apps.get_model("shifts", "FeedEvent")
    now = timezone.now()
    today = timezone.localdate()

    def primary(shift):
        seen = set()
        while shift is not None and shift.primary_shift_id \
                and shift.pk not in seen:
            seen.add(shift.pk)
            shift = Shift.objects.filter(
                pk=shift.primary_shift_id).first()
        return shift

    joins = (JoinRequest.objects.select_related("party", "party__shift")
             .filter(status__in=["pending", "accepted"]))
    for join in joins:
        party = join.party
        shift = primary(party.shift) if party.shift_id else None
        if join.status == "accepted" and shift is not None \
                and party.status != "cancelled":
            already_team = ShiftOffer.objects.filter(
                shift=shift, family_id=join.family_id,
                status__in=["accepted", "completed"]).exists()
            if not already_team:
                status = "completed" if shift.date < today else "accepted"
                live = ShiftOffer.objects.filter(
                    shift=shift, family_id=join.family_id,
                    status="offered").first()
                if live is not None:
                    live.role = "contributor"
                    live.accepted_role = "contributor"
                    live.status = status
                    live.responded_at = join.responded_at or now
                    live.save(update_fields=[
                        "role", "accepted_role", "status",
                        "responded_at", "updated_at"])
                else:
                    ShiftOffer.objects.create(
                        shift=shift, family_id=join.family_id,
                        role="contributor", accepted_role="contributor",
                        status=status, source="manual",
                        responded_at=join.responded_at or now)
        join.status = "cancelled"
        join.responded_at = join.responded_at or now
        join.save(update_fields=["status", "responded_at", "updated_at"])

    for photo in Photo.objects.filter(
            shift__isnull=True, party__shift__isnull=False
    ).select_related("party"):
        photo.shift_id = photo.party.shift_id
        photo.save(update_fields=["shift", "updated_at"])

    FeedEvent.objects.filter(kind="party_joined").update(
        kind="contributor_joined")
    CookingParty.objects.filter(status="full").update(status="open")


class Migration(migrations.Migration):
    dependencies = [
        ("shifts", "0021_shared_invite_link_unlimited_uses"),
    ]

    operations = [
        migrations.RunPython(fold, migrations.RunPython.noop),
    ]
