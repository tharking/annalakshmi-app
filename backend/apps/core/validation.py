"""Shared validation for IDs and integer fields passed directly to ORM calls."""

from uuid import UUID

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from apps.shelters.models import Shelter

# Realistic caps (Parth PR #214 split A): shelters need tens/hundreds
# of meals, generation is at most a year, menu batches already capped
# at 1000, and list pagination never needs a huge offset.
MAX_MEALS_NEEDED = 1000
MAX_MEALS_DELIVERED = 5000
MAX_WEEKS = 52
MAX_CUSTOM_SERVES = 1000
MAX_PAGE_OFFSET = 100_000


def whole_number(value, field, *, maximum):
    if isinstance(value, str):
        value = value.strip()
        if value.isascii() and value.isdecimal() and len(value) <= 10:
            value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValidationError({
            "detail": f"{field} must be a whole number from 1 to {maximum}."})
    return value


def uuid_value(value, field):
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValidationError({"detail": f"{field} must be a valid ID."})


def shelter_from_id(value):
    return get_object_or_404(
        Shelter.objects.select_related("program"), pk=uuid_value(value, "shelter"))
