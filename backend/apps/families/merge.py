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
import logging

from django.apps import apps
from django.db import IntegrityError, transaction

from .models import Consent, Family, FamilyMember

logger = logging.getLogger(__name__)

_FILL_FIELDS = ("home_address", "home_zip", "zelle_handle",
                "venmo_handle", "paypal_handle",
                "payment_display_name")
_MEMBER_FILL = ("name", "phone", "whatsapp_id")


def _merge_member_into(existing, absorbed):
    """Fold absorbed member into the surviving same-person member."""
    # Detach unique identity fields from the absorbed record first,
    # so transferring phone/user onto the surviving record cannot
    # trip the one-number-one-family / one-login constraints.
    detach = []
    if absorbed.user_id and not existing.user_id:
        detach.append("user")
    if absorbed.phone and not existing.phone:
        detach.append("phone")
    absorbed_user_id, absorbed_phone = absorbed.user_id, absorbed.phone
    if detach:
        if "user" in detach:
            absorbed.user = None
        if "phone" in detach:
            absorbed.phone = ""
        absorbed.save(update_fields=[*detach, "updated_at"])
        absorbed.user_id, absorbed.phone = absorbed_user_id, absorbed_phone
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
    if absorbed.is_minor_override and not existing.is_minor_override:
        existing.is_minor_override = True
        changed.append("is_minor_override")
    if changed:
        existing.save(update_fields=[*changed, "updated_at"])
    # Privacy opt-outs move unchanged; an existing choice wins.
    # Only current opt-out kinds move (old kinds are dead).
    for consent in absorbed.consents.filter(kind__in=Consent.Kind.values):
        Consent.objects.get_or_create(
            member=existing, kind=consent.kind,
            defaults={"granted": consent.granted})
    # Move every other row pointing at the absorbed member
    # (volunteer hours, action tokens, claim conflicts...) before
    # deleting it: those FKs cascade, so deleting first would
    # silently erase the person's hours. A duplicate of a
    # surviving row (same Signup hours, same consent kind) is
    # dropped; the surviving record's choice wins, so an
    # unchecked/rejected entry is never resurrected.
    for model in apps.get_models():
        if model in (FamilyMember, Consent):
            continue
        for field in model._meta.get_fields():
            if getattr(field, "related_model", None) is not FamilyMember:
                continue
            if field.many_to_many:
                for row in model.objects.filter(**{field.name: absorbed}):
                    getattr(row, field.name).remove(absorbed)
                    getattr(row, field.name).add(existing)
            elif field.many_to_one or field.one_to_one:
                for row in model.objects.filter(
                        **{field.name: absorbed}):
                    try:
                        with transaction.atomic():
                            setattr(row, field.name, existing)
                            row.save(update_fields=[field.name])
                    except IntegrityError:
                        row.delete()
    absorbed.delete()
    return existing


@transaction.atomic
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
        # Family notes are read by the family and organizers; who
        # merged goes to the server log by user id, never a phone
        # number in the note (docs/privacy.md, PR #241 follow-up).
        note = (f"Merged family '{absorbed.name}' "
                f"({absorbed.pk}) into this family.")
        if actor is not None:
            logger.warning("family_merge absorbed %s into %s by user %s",
                           absorbed.pk, surviving.pk, actor.pk)
        surviving.notes = (surviving.notes + "\n" + note).strip()
        surviving.save()

        has_primary = surviving.members.filter(is_primary=True).exists()
        for member in list(absorbed.members.all()):
            same = None
            if member.phone:
                same = surviving.members.filter(phone=member.phone).first()
            if same is None and member.user_id:
                same = surviving.members.filter(user_id=member.user_id).first()
            if same is None:
                # Same person recorded twice, one side name-only
                # (parent added the name, kid later signed up):
                # case-insensitive exact name + same minor flag
                # folds into one record, history together.
                for candidate in surviving.members.filter(
                        name__iexact=member.name):
                    if bool(candidate.is_minor_override) == bool(
                            member.is_minor_override) and not (
                            candidate.phone and member.phone
                            and candidate.phone != member.phone):
                        same = candidate
                        break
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
