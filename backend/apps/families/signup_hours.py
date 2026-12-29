"""Signup hours: everyone in a family that served counts by default."""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.shifts.models import ServiceRecord
from apps.shifts.services import grouped_shifts, primary_of

from .models import VolunteerHours

SIGNUP_HOURS = 3  # host, contributors and delivery alike


@receiver(post_save, sender=ServiceRecord)
def add_signup_hours(sender, instance, **kwargs):
    if not (instance.shift_id and instance.verified):
        return
    shift = primary_of(instance.shift)
    for member in instance.family.members.all():
        # get_or_create keeps an unchecked or adjusted entry as it is.
        VolunteerHours.objects.get_or_create(
            member=member, shift=shift, defaults={
                "date": shift.date, "hours": SIGNUP_HOURS,
                "description": f"Signup: {shift.shelter.name}"[:200],
                "status": VolunteerHours.Status.APPROVED})


@receiver(post_delete, sender=ServiceRecord)
def remove_signup_hours(sender, instance, **kwargs):
    if not instance.shift_id or instance.shift is None:
        return
    shift = primary_of(instance.shift)
    if ServiceRecord.objects.filter(
            family_id=instance.family_id, verified=True,
            shift__in=grouped_shifts(shift)).exists():
        return
    VolunteerHours.objects.filter(
        shift=shift, member__family_id=instance.family_id).delete()
