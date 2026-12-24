"""Refine nearby-shelter grouping to one primary Sunday.

Shift.group_id (a shared UUID) becomes Shift.primary_shift: the
host-assigned Sunday is the primary (null), linked shelters point
at it. The group party/delivery run/pics/menu consolidate onto the
primary; linked shifts keep shelter + meals_needed. Cancelled
members detach instead of linking. Reverse restores a shared
group_id (the primary's id) for grouped shifts and their party.
"""
from django.db import migrations, models
import django.db.models.deletion


def group_to_primary(apps, schema_editor):
    Shift = apps.get_model("shifts", "Shift")
    CookingParty = apps.get_model("shifts", "CookingParty")
    DeliveryRun = apps.get_model("shifts", "DeliveryRun")
    Photo = apps.get_model("shifts", "Photo")

    group_ids = (Shift.objects.filter(group_id__isnull=False)
                 .values_list("group_id", flat=True).distinct())
    for group_id in group_ids:
        members = list(Shift.objects.filter(group_id=group_id)
                       .select_related("shelter").order_by("created_at"))
        party = CookingParty.objects.filter(group_id=group_id).first()
        live = [m for m in members if m.status != "cancelled"]
        for member in members:
            if member.status == "cancelled":
                member.group_basis = ""
                member.save(update_fields=["group_basis", "updated_at"])
        if len(live) < 2:
            if party is not None:
                party.total_meals = None
                if live:
                    party.shift = live[0]
                party.save()
            continue
        # The party was created on the host-assigned Sunday, so its
        # shift is the primary; otherwise earliest created wins.
        primary = next(
            (m for m in live if party is not None
             and m.pk == party.shift_id), live[0])
        linked = [m for m in live if m.pk != primary.pk]
        # Consolidate primary-only state before linking.
        if not primary.menu_items.exists():
            for member in linked:
                items = list(member.menu_items.all())
                if items:
                    primary.menu_items.set(items)
                    break
        if not primary.host_submitted_at:
            for member in linked:
                if member.host_submitted_at:
                    primary.host_attendees = member.host_attendees
                    primary.host_meal = member.host_meal
                    primary.host_meals_count = member.host_meals_count
                    primary.host_submitted_at = member.host_submitted_at
                    primary.host_submitted_by_id = \
                        member.host_submitted_by_id
                    primary.posted_at = member.posted_at
                    primary.posted_by_id = member.posted_by_id
                    break
        primary.group_basis = ""
        primary.save()
        Photo.objects.filter(shift__in=linked).update(shift=primary)
        primary_run = DeliveryRun.objects.filter(shift=primary).first()
        for member in linked:
            member.primary_shift = primary
            member.status = primary.status
            member.host_attendees = ""
            member.host_meal = ""
            member.host_meals_count = None
            member.host_submitted_at = None
            member.host_submitted_by = None
            member.posted_at = None
            member.posted_by = None
            member.save()
            member.menu_items.clear()
            for run in DeliveryRun.objects.filter(shift=member):
                if primary_run is None:
                    run.shift = primary
                    run.save(update_fields=["shift", "updated_at"])
                    primary_run = run
                elif run.status not in ("delivered", "confirmed"):
                    run.delete()
            # One party, on the primary: cancel open linked parties.
            for other_party in CookingParty.objects.filter(
                    shift=member).exclude(status="cancelled"):
                if party is None or other_party.pk != party.pk:
                    other_party.join_requests.filter(
                        status__in=["pending", "accepted"]).update(
                        status="cancelled")
                    other_party.status = "cancelled"
                    other_party.save(
                        update_fields=["status", "updated_at"])
        if party is not None:
            party.shift = primary
            party.total_meals = sum(m.meals_needed for m in live)
            party.save()


def primary_to_group(apps, schema_editor):
    Shift = apps.get_model("shifts", "Shift")
    CookingParty = apps.get_model("shifts", "CookingParty")
    for primary in Shift.objects.filter(
            primary_shift__isnull=True, linked_shifts__isnull=False
    ).distinct():
        Shift.objects.filter(
            models.Q(pk=primary.pk)
            | models.Q(primary_shift=primary)).update(
            group_id=primary.pk)
        CookingParty.objects.filter(shift=primary).update(
            group_id=primary.pk)


class Migration(migrations.Migration):
    # Data migration updates FK rows, then RemoveField ALTERs the
    # same tables: inside one transaction Postgres refuses with
    # "pending trigger events". Non-atomic lets each step commit.
    atomic = False

    dependencies = [
        ("shifts", "0010_shelter_coords_shift_grouping"),
    ]

    operations = [
        migrations.AddField(
            model_name="shift",
            name="primary_shift",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="linked_shifts", to="shifts.shift"),
        ),
        migrations.RunPython(group_to_primary, primary_to_group),
        migrations.RemoveConstraint(
            model_name="cookingparty",
            name="uniq_one_party_per_shift_group",
        ),
        migrations.RemoveField(model_name="cookingparty", name="group_id"),
        migrations.RemoveField(model_name="shift", name="group_id"),
        migrations.AddConstraint(
            model_name="shift",
            constraint=models.CheckConstraint(
                condition=models.Q(primary_shift__isnull=True)
                | ~models.Q(primary_shift=models.F("id")),
                name="shift_primary_not_self"),
        ),
    ]
