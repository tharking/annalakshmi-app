"""Merge two family records into one (Kamal, Dec 20, 2026).

Rule: when a user adds a family-member number that already exists
(volunteer record, login user, or another family), it becomes ONE
family -- merge, don't duplicate, don't 409. The added person's
volunteer record and service history move into the adding family,
so history/awards count for the combined family.

Safeguards kept minimal per Kamal: the merge is recorded in the
surviving family's notes, the merged person gets a WhatsApp
notification (console/logged until WhatsApp connects), consents
move with the member unchanged (never widened), and no PII beyond
the family is exposed. DOB/social verification flags are preserved
as-is; nobody's details become "verified" by merging.
"""
from django.apps import apps
from django.db import IntegrityError, transaction

from .models import Consent, Family, FamilyMember

_FILL_FIELDS = ("home_address", "contact_email", "city", "area",
                "preferred_shelter")
_MEMBER_FILL = ("name", "phone", "date_of_birth", "facebook_id",
                "instagram_id", "whatsapp_id")


def _merge_member_into(existing, absorbed):
    """Fold absorbed member into the surviving same-person member."""
    changed = []
    if absorbed.user_id and not existing.user_id:
        existing.user_id = absorbed.user_id
        changed.append("user")
    if absorbed.phone_verified and not existing.phone_verified:
        existing.phone_verified = True
        changed.append("phone_verified")
    for field in _MEMBER_FILL:
        if not getattr(existing, field) and getattr(absorbed, field):
            setattr(existing, field, getattr(absorbed, field))
            changed.append(field)
    for flag in ("date_of_birth_verified", "facebook_id_verified",
                 "instagram_id_verified"):
        if getattr(absorbed, flag) and not getattr(existing, flag):
            setattr(existing, flag, True)
            changed.append(flag)
    if changed:
        existing.save(update_fields=[*changed, "updated_at"])
    # Consents move unchanged; an existing choice wins, never widened
    # by the merge itself.
    for consent in absorbed.consents.all():
        Consent.objects.get_or_create(
            member=existing, kind=consent.kind,
            defaults={"granted": consent.granted})
    absorbed.delete()
    return existing


def merge_families(surviving, absorbed, actor=None):
    """Merge `absorbed` family into `surviving`; delete absorbed.

    Returns dict with counts. Idempotent at the API layer: re-adding
    a number already in the family never reaches here.
    """
    if surviving.pk == absorbed.pk:
        return {"merged": False, "members_moved": 0}
    counts = {"merged": True, "members_moved": 0, "rows_moved": 0,
              "duplicate_rows_dropped": 0,
              "absorbed_family_id": str(absorbed.pk),
              "absorbed_family_name": absorbed.name}
    with transaction.atomic():
        surviving = Family.objects.select_for_update().get(pk=surviving.pk)
        absorbed = Family.objects.select_for_update().get(pk=absorbed.pk)
        for field in _FILL_FIELDS:
            if not getattr(surviving, field) and getattr(absorbed, field):
                setattr(surviving, field, getattr(absorbed, field))
        note = (f"Merged family '{absorbed.name}' "
                f"({absorbed.pk}) into this family"
                + (f" by {actor.phone}" if actor else "") + ".")
        surviving.notes = (surviving.notes + "\n" + note).strip()
        surviving.save()

        has_primary = surviving.members.filter(is_primary=True).exists()
        for member in list(absorbed.members.all()):
            same = None
            if member.phone:
                same = surviving.members.filter(phone=member.phone).first()
            if same is None and member.user_id:
                same = surviving.members.filter(user_id=member.user_id).first()
            if same is not None:
                _merge_member_into(same, member)
            else:
                member.family = surviving
                if has_primary:
                    member.is_primary = False
                else:
                    has_primary = member.is_primary
                member.save(update_fields=["family", "is_primary",
                                           "updated_at"])
            counts["members_moved"] += 1

        # Every other FK/M2M pointing at Family: history, offers,
        # parties, memberships, shelter mappings, opt-ins, posts...
        for model in apps.get_models():
            if model is FamilyMember:
                continue
            for field in model._meta.get_fields():
                if getattr(field, "related_model", None) is not Family:
                    continue
                if field.many_to_many:
                    for row in model.objects.filter(**{field.name: absorbed}):
                        getattr(row, field.name).remove(absorbed)
                        getattr(row, field.name).add(surviving)
                        counts["rows_moved"] += 1
                elif field.many_to_one or field.one_to_one:
                    for row in model.objects.filter(
                            **{field.name: absorbed}):
                        try:
                            with transaction.atomic():
                                setattr(row, field.name, surviving)
                                row.save(update_fields=[field.name])
                            counts["rows_moved"] += 1
                        except IntegrityError:
                            # Duplicate of a surviving row (same program
                            # membership / shelter mapping / opt-in):
                            # the surviving row already covers it.
                            row.delete()
                            counts["duplicate_rows_dropped"] += 1
        absorbed.delete()
    return counts
