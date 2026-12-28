"""Nearby-shelter family mapping (no main/primary shelter).

Selecting a nearby shelter maps the family to that shelter plus
every other active shelter in the same program within a direct
10-mile radius of the picked shelter (never transitive chaining:
A-B and B-C within 10 miles does not pull C in when A is picked
unless A-C is also within 10 miles).

Distance-only: a shelter without coordinates maps nobody nearby
(no same-city/area fallback for mapping people; Signup grouping
keeps its own fallback in shifts.services.shelter_group_basis).
Organizers see ``coordinates_missing`` on the shelter so they can
add coordinates to enable auto-mapping.

Sticky leaves: an existing mapping row that is inactive (left /
removed) or eligible=False is never resurrected or rewritten by
auto-mapping, backfill, or new-shelter attach. Only an explicit
pick/join of that exact shelter reactivates it (and even then an
organizer's eligible=False is kept unless the caller forces it).
"""
import math

from django.db import transaction

from .models import Shelter, ShelterVolunteer

NEARBY_RADIUS_MILES = 10.0


def has_coordinates(shelter):
    return shelter.latitude is not None and shelter.longitude is not None


def miles_between(a, b):
    """Haversine miles between two shelters, or None when either
    shelter has no coordinates."""
    if not (has_coordinates(a) and has_coordinates(b)):
        return None
    lat1, lon1 = math.radians(a.latitude), math.radians(a.longitude)
    lat2, lon2 = math.radians(b.latitude), math.radians(b.longitude)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2)
         * math.sin((lon2 - lon1) / 2) ** 2)
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def nearby_shelters(shelter, include_self=True):
    """Active shelters in the same program within a direct 10-mile
    radius of ``shelter`` (distance only), name order. The picked
    shelter itself is included when active, even without
    coordinates; without coordinates it has no neighbors."""
    if not shelter.is_active:
        return []
    out = []
    for other in Shelter.objects.filter(
            program_id=shelter.program_id, is_active=True):
        if other.id == shelter.id:
            if include_self:
                out.append(other)
            continue
        miles = miles_between(shelter, other)
        if miles is not None and miles <= NEARBY_RADIUS_MILES:
            out.append(other)
    return sorted(out, key=lambda s: s.name)


def mapped_shelters(program, family):
    """Shelters this family is actively mapped to (active eligible
    mapping, active shelter) in ``program``, name order. This set
    replaces the old single main shelter everywhere."""
    if program is None or family is None:
        return []
    return list(Shelter.objects.filter(
        program=program, is_active=True,
        volunteer_mappings__family=family,
        volunteer_mappings__is_active=True,
        volunteer_mappings__eligible=True).order_by("name").distinct())


def mapped_shelter_ids(program, family):
    return [str(s.id) for s in mapped_shelters(program, family)]


def mapped_shelter_names(program, family):
    return [s.name for s in mapped_shelters(program, family)]


def _create_missing_mappings(family, shelters, actor=None,
                             source=ShelterVolunteer.Source.NEARBY):
    """Create active eligible mappings only where no row exists.
    Existing rows (active, left/inactive, or ineligible) are never
    touched: a per-shelter leave sticks. Returns created shelters."""
    if not shelters:
        return []
    existing = set(ShelterVolunteer.objects.filter(
        family=family, shelter__in=shelters).values_list(
        "shelter_id", flat=True))
    created = []
    for shelter in shelters:
        if shelter.id in existing:
            continue
        ShelterVolunteer.objects.create(
            shelter=shelter, family=family, is_active=True,
            eligible=True, preferred=False, source=source,
            added_by=actor)
        created.append(shelter)
    return created


@transaction.atomic
def map_family_to_nearby(family, shelter, actor=None,
                         source=ShelterVolunteer.Source.SELF,
                         picked_eligible=None, picked_notes=None):
    """Explicit pick/join: map ``family`` to ``shelter`` plus every
    active shelter within a direct 10-mile radius of it.

    The picked shelter is explicit, so its row is created or
    reactivated; ``picked_eligible=None`` keeps an organizer's
    eligible=False on rejoin (True/False forces it, organizer and
    import paths). Neighbors are create-only, so a sticky leave or
    ineligible row at a neighbor is respected.

    Returns {mapping, picked_created, added_shelters,
    mapped_shelters, coordinates_missing} where added_shelters are
    the neighbor shelters newly mapped by this call.
    """
    existing = ShelterVolunteer.objects.filter(
        shelter=shelter, family=family).first()
    defaults = {"is_active": True, "preferred": False}
    if existing is None or not existing.is_active:
        # Fresh pick/rejoin records who mapped it; re-picking a
        # shelter the family already serves is a no-op for the row
        # itself (source/added_by preserved), neighbors still expand.
        defaults.update(source=source, added_by=actor)
    if picked_eligible is not None:
        defaults["eligible"] = picked_eligible
    if picked_notes is not None:
        defaults["notes"] = picked_notes
    if existing is None:
        defaults.setdefault("eligible", True)
    mapping, created = ShelterVolunteer.objects.update_or_create(
        shelter=shelter, family=family, defaults=defaults)
    # Retired main-shelter storage never lingers past a pick.
    ShelterVolunteer.objects.filter(
        family=family, shelter__program_id=shelter.program_id,
        preferred=True).update(preferred=False)
    if family.preferred_shelter_id is not None:
        family.preferred_shelter = None
        family.save(update_fields=["preferred_shelter", "updated_at"])
    neighbors = nearby_shelters(shelter, include_self=False)
    added = _create_missing_mappings(family, neighbors, actor=actor)
    return {
        "mapping": mapping,
        "picked_created": created,
        "added_shelters": added,
        "mapped_shelters": mapped_shelters(shelter.program, family),
        "coordinates_missing": not has_coordinates(shelter),
    }


@transaction.atomic
def attach_families_to_shelter(shelter, actor=None):
    """New / moved / reopened shelter: map every family actively
    serving a shelter within 10 miles onto this shelter too.

    Create-only per family, so a family that already left this
    shelter (inactive row) or was made ineligible is never
    resurrected. No coordinates or inactive shelter: nobody is
    attached. Returns the list of families newly added."""
    if not shelter.is_active or not has_coordinates(shelter):
        return []
    neighbor_ids = [s.id for s in nearby_shelters(
        shelter, include_self=False)]
    if not neighbor_ids:
        return []
    from apps.families.models import Family
    from apps.programs.models import ProgramMembership

    family_ids = set(ShelterVolunteer.objects.filter(
        shelter_id__in=neighbor_ids, is_active=True, eligible=True,
        family__is_active=True,
        family__program_memberships__program_id=shelter.program_id,
        family__program_memberships__status=(
            ProgramMembership.Status.ACTIVE)).values_list(
        "family_id", flat=True))
    already = set(ShelterVolunteer.objects.filter(
        shelter=shelter, family_id__in=family_ids).values_list(
        "family_id", flat=True))
    added = []
    for family in Family.objects.filter(
            id__in=family_ids - already).order_by("name"):
        ShelterVolunteer.objects.create(
            shelter=shelter, family=family, is_active=True,
            eligible=True, preferred=False,
            source=ShelterVolunteer.Source.NEARBY, added_by=actor)
        added.append(family)
    return added


@transaction.atomic
def backfill_nearby_mappings():
    """Expand every family's existing active eligible mappings to
    their direct 10-mile neighbors, respecting sticky rows, then
    clear the retired main-shelter storage (preferred flags and
    family.preferred_shelter).

    A legacy preferred_shelter with no mapping row at all counts
    as an anchor (that family was auto-offered from it), so it is
    mapped plus its neighbors instead of losing its shelters; a
    preferred shelter whose row is inactive/ineligible is a sticky
    leave and is not resurrected. Anchors are the mappings that
    existed before the backfill, so expansion is direct-radius
    only, never transitive through newly added rows.

    The data migration carries its own copy of this logic against
    historical models; keep the two in step. Returns counts.
    """
    # Anchors exclude nearby-source rows: those were created by
    # auto-mapping itself, so re-running the backfill stays
    # direct-radius and idempotent instead of chaining outward.
    anchors = list(ShelterVolunteer.objects.filter(
        is_active=True, eligible=True,
        shelter__is_active=True).exclude(
        source=ShelterVolunteer.Source.NEARBY).select_related(
        "shelter", "family"))
    anchor_pairs = {(m.family_id, m.shelter_id) for m in anchors}
    from apps.families.models import Family

    for family in Family.objects.filter(
            preferred_shelter__isnull=False,
            preferred_shelter__is_active=True).select_related(
            "preferred_shelter"):
        shelter = family.preferred_shelter
        if (family.id, shelter.id) in anchor_pairs:
            continue
        if ShelterVolunteer.objects.filter(
                family=family, shelter=shelter).exists():
            continue  # sticky leave / ineligible: never resurrect
        ShelterVolunteer.objects.create(
            shelter=shelter, family=family, is_active=True,
            eligible=True, preferred=False,
            source=ShelterVolunteer.Source.NEARBY)
        anchors.append(ShelterVolunteer(family=family, shelter=shelter))

    created = 0
    # Neighbors per anchor shelter, computed once.
    neighbors_by_shelter = {}
    for anchor in anchors:
        shelter = anchor.shelter
        if shelter.id not in neighbors_by_shelter:
            neighbors_by_shelter[shelter.id] = nearby_shelters(
                shelter, include_self=False)
        created += len(_create_missing_mappings(
            anchor.family, neighbors_by_shelter[shelter.id]))

    preferred_cleared = ShelterVolunteer.objects.filter(
        preferred=True).update(preferred=False)
    family_preferred_cleared = Family.objects.filter(
        preferred_shelter__isnull=False).update(preferred_shelter=None)
    return {"anchors": len(anchors), "mappings_created": created,
            "preferred_cleared": preferred_cleared,
            "family_preferred_cleared": family_preferred_cleared}
