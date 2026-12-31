from django.db.models import Q
from rest_framework.exceptions import ValidationError

from apps.core.validation import uuid_value

from .models import MenuItem


def menu_selection(data, program):
    values = data.get("menu_item_ids", [])
    if values is None:
        values = []
    if not isinstance(values, list):
        raise ValidationError({"detail": "menu_item_ids must be a list."})
    if len(values) > 100:
        raise ValidationError({"detail": "menu_item_ids has too many items."})
    ids = {uuid_value(value, "menu_item_ids") for value in values}
    items = list(MenuItem.objects.filter(
        Q(program__isnull=True) | Q(program=program), pk__in=ids, is_active=True))
    if len(items) != len(ids):
        raise ValidationError({"detail": "One menu item was not found."})
    return items
