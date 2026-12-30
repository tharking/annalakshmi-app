from django.db.models import Q
from rest_framework.exceptions import ValidationError

from apps.core.validation import uuid_value, whole_number

from .models import MenuItem, ShiftOffer


def menu_selection(data, program):
    values = data.get("menu_item_ids", [])
    if not isinstance(values, list):
        raise ValidationError({"detail": "menu_item_ids must be a list."})
    ids = {uuid_value(value, "menu_item_ids") for value in values}
    items = list(MenuItem.objects.filter(
        Q(program__isnull=True) | Q(program=program), pk__in=ids, is_active=True))
    if len(items) != len(ids):
        raise ValidationError({"detail": "One menu item was not found."})
    return items


def signup_counts(data, role):
    counts = {key: whole_number(data[key], key)
              for key in ("meals_pledged", "people_attending") if key in data}
    if counts and role == ShiftOffer.Role.DELIVERY:
        raise ValidationError({"detail": "Estimates are for cooking roles only."})
    return counts
