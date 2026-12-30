"""Shared validation for IDs and integer fields passed directly to ORM calls."""

from uuid import UUID

from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from apps.shelters.models import Shelter


def whole_number(value, field, *, maximum=2_147_483_647):
    if isinstance(value, str):
        value = value.strip()
        if value.isascii() and value.isdecimal() and len(value) <= 10:
            value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValidationError({
            "detail": f"{field} must be a whole number from 1 to {maximum}."})
    return value


def uuid_value(value, field):
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValidationError({"detail": f"{field} must be a valid ID."})


def shelter_from_id(value):
    return get_object_or_404(
        Shelter.objects.select_related("program"), pk=uuid_value(value, "shelter"))
