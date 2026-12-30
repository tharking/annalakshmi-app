"""Signup hours: everyone in a family that served counts by default."""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.shifts.models import ServiceRecord
from apps.shifts.services import grouped_shifts, primary_of

from .models import VolunteerHours, VolunteerHoursChange

# Flat for host, contributors and delivery; one per person per Signup.
SIGNUP_HOURS = 3


@receiver(post_save, sender=ServiceRecord)
def add_signup_hours(sender, instance, **kwargs):
    if not instance.verified:
        return
    if not instance.shift_id:
        add_imported_hours(instance)
        return
    shift = primary_of(instance.shift)
    for member in instance.family.members.all():
        # get_or_create keeps an unchecked or adjusted entry as it is.
        entry, created = VolunteerHours.objects.get_or_create(
            member=member, shift=shift, defaults={
                "date": shift.date, "hours": SIGNUP_HOURS,
                "description": f"Signup: {shift.shelter.name}"[:200],
                "status": VolunteerHours.Status.APPROVED})
        if not created:
            continue
        # A manual entry for the same day would count the service twice.
        for manual in VolunteerHours.objects.filter(
                member=member, date=shift.date, shift__isnull=True,
                service_record__isnull=True,
        ).exclude(status=VolunteerHours.Status.REJECTED):
            old = manual.status
            manual.status = VolunteerHours.Status.REJECTED
            manual.save(update_fields=["status", "updated_at"])
            VolunteerHoursChange.objects.create(
                entry=manual, old_hours=manual.hours, new_hours=manual.hours,
                old_status=old, new_status=manual.status,
                reason="Replaced by Signup hours for the same day")


@receiver(post_delete, sender=ServiceRecord)
def remove_signup_hours(sender, instance, **kwargs):
    if not instance.shift_id:
        if ServiceRecord.objects.filter(
                family_id=instance.family_id, verified=True,
                shift__isnull=True, service_date=instance.service_date,
                shelter_id=instance.shelter_id).exists():
            return
        rows = VolunteerHours.objects.filter(service_record_id=instance.pk)
        rows.filter(changes__isnull=False).update(
            status=VolunteerHours.Status.REJECTED)
        rows.filter(changes__isnull=True).delete()
        return
    shift = primary_of(instance.shift)
    if ServiceRecord.objects.filter(
            family_id=instance.family_id, verified=True,
            shift__in=grouped_shifts(shift)).exists():
        return
    rows = VolunteerHours.objects.filter(
        shift=shift, member__family_id=instance.family_id)
    # Keep entries someone touched, so a re-record can't undo their choice.
    rows.filter(changes__isnull=False).update(
        status=VolunteerHours.Status.REJECTED)
    rows.filter(changes__isnull=True).delete()


def add_imported_hours(instance):
    """Verified past service, once per family/date/shelter (#211)."""
    duplicate = ServiceRecord.objects.filter(
        family_id=instance.family_id, verified=True, shift__isnull=True,
        service_date=instance.service_date, shelter_id=instance.shelter_id,
    ).order_by("created_at", "id").first()
    record = duplicate or instance
    name = record.shelter.name if record.shelter else "Past service"
    for member in record.family.members.all():
        entry, created = VolunteerHours.objects.get_or_create(
            member=member, service_record=record, defaults={
                "date": record.service_date, "hours": SIGNUP_HOURS,
                "description": f"Past service: {name}"[:200],
                "status": VolunteerHours.Status.APPROVED})
        if not created:
            continue
        for manual in VolunteerHours.objects.filter(
                member=member, date=record.service_date,
                shift__isnull=True, service_record__isnull=True,
        ).exclude(status=VolunteerHours.Status.REJECTED):
            old = manual.status
            manual.status = VolunteerHours.Status.REJECTED
            manual.save(update_fields=["status", "updated_at"])
            VolunteerHoursChange.objects.create(
                entry=manual, old_hours=manual.hours,
                new_hours=manual.hours, old_status=old,
                new_status=manual.status,
                reason="Replaced by past service hours for the same day")
