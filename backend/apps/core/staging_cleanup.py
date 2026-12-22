"""Staging/local cleanup of fixture shelters that inflate counts.

Journey/simulation runs on staging create throwaway shelters with
unrealistic names (demo/test/sim/fixture wording, capacity-style
"cap" + number names, numbered shelters). Those shelters stay
active forever, so shelter counts and picker lists keep growing
with places that do not exist. This cleanup deactivates only
active shelters whose names match those fixture patterns and
cancels their future open/offered shifts. It never touches the
five real starting shelters or realistic names: the keyword
patterns need a word boundary (Simpson / Testament / Capitol Hill
are safe) and a standalone number next to an address word
(Highway 99, Building 2, 5th Street) is not a fixture pattern.

Staging/local only — the admin view refuses production outright.
Dry-run reports exactly what a run would do; a run is idempotent
(already-inactive shelters and already-cancelled shifts are not
counted again). History is kept: shelters are deactivated, never
deleted, and past/assigned/completed shifts are left alone.
"""
import re

from django.db import transaction
from django.utils import timezone

from apps.shelters.models import STARTING_SHELTERS, Shelter
from apps.shifts.models import ReplacementRequest, Shift, ShiftOffer


def _normalize(name):
    # The five real shelters are normalized the same way candidate
    # names are, so "PorchLight" / curly-apostrophe variants of a
    # real name stay protected.
    return " ".join(
        str(name or "").replace("’", "'").replace("‘", "'")
        .split()).lower()


_REAL_SHELTER_NAMES = {_normalize(name) for name in STARTING_SHELTERS}

# demo/test/sim/fixture wording as its own word (separators such as
# space, hyphen and underscore all count; a trailing number is
# fine). The lookarounds keep Simpson, Testament and Demonstration
# style realistic names out.
_FIXTURE_WORD_RE = re.compile(
    r"(?<![a-z])(?:demo|demos|test|tests|testing|sim|sims|"
    r"simulation|simulated|fixture|fixtures)(?![a-z])")
# CamelCase fixture names with no separator: DemoShelter, SimHouse.
_FIXTURE_CAMEL_RE = re.compile(
    r"(?:^|(?<=[a-z]))(?:Demo|Test|Sim|Fixture)(?=[A-Z0-9])")
# Capacity-style fixture names: "cap" immediately followed by a
# number (Cap40, Cap 40, Cap-40). "Capitol Hill" has no number
# after "cap", so it never matches.
_CAP_NUMBER_RE = re.compile(r"(?<![a-z])cap\s*[-#:]?\s*\d+")
# Numbered shelter wording: a shelter/house/place word directly
# followed by a number.
_NUMBERED_PLACE_RE = re.compile(
    r"(?<![a-z])(?:shelter|shelters|house|home|center|centre|"
    r"mission|place|site|location)\s+#?\d+(?![a-z0-9])")
# A "#<number>" marker anywhere is a fixture label, not a name.
_HASH_NUMBER_RE = re.compile(r"#\s*\d+")
# Words that make a nearby standalone number an address, not a
# fixture number: Highway 99 Shelter, Building 2, Route 66 House.
_ADDRESS_WORDS = {
    "highway", "hwy", "route", "street", "st", "avenue", "ave",
    "road", "rd", "boulevard", "blvd", "drive", "dr", "lane", "ln",
    "court", "ct", "place", "pl", "floor", "suite", "ste", "unit",
    "room", "building", "bldg", "block", "lot", "exit", "mile",
}


def is_staging_fixture_shelter_name(name):
    """True only for unrealistic fixture shelter names.

    The five real starting shelters and realistic names (including
    ones merely containing demo/test/sim letters, or carrying an
    address number) return False."""
    normalized = _normalize(name)
    if not normalized or normalized in _REAL_SHELTER_NAMES:
        return False
    if (_FIXTURE_WORD_RE.search(normalized)
            or _FIXTURE_CAMEL_RE.search(str(name or ""))
            or _CAP_NUMBER_RE.search(normalized)
            or _NUMBERED_PLACE_RE.search(normalized)
            or _HASH_NUMBER_RE.search(normalized)):
        return True
    # Any other standalone number (trailing, parenthesized, or in
    # the middle) marks a numbered fixture, unless it belongs to
    # an address phrase.
    # Ordinals stay attached to their number (5th Street), so only
    # a pure-digit word counts as a standalone fixture number.
    words = re.findall(r"[a-z]+|\d+(?:st|nd|rd|th)?", normalized)
    for index, word in enumerate(words):
        if not word.isdigit():
            continue
        neighbours = {
            words[index - 1] if index else "",
            words[index + 1] if index + 1 < len(words) else "",
        }
        if neighbours & _ADDRESS_WORDS:
            continue
        return True
    return False


def cleanup_staging_fixtures(dry_run=True):
    """Deactivate fixture shelters + cancel their future
    open/offered shifts. Returns counts and shelter names.

    Dry-run writes nothing and reports the would-be counts. A run
    is one transaction and idempotent: a second run finds no
    active fixture shelters and reports zeroes."""
    today = timezone.localdate()
    shelters = [
        shelter for shelter in Shelter.objects.filter(
            is_active=True).order_by("name")
        if is_staging_fixture_shelter_name(shelter.name)
    ]
    shelter_ids = [shelter.id for shelter in shelters]
    shifts = list(Shift.objects.filter(
        shelter_id__in=shelter_ids, date__gte=today,
        status__in=[Shift.Status.OPEN, Shift.Status.OFFERED])
        .order_by("date", "shelter__name"))
    shift_ids = [shift.id for shift in shifts]
    offers = ShiftOffer.objects.filter(
        shift_id__in=shift_ids, status=ShiftOffer.Status.OFFERED)
    counts = {
        "shelters_deactivated": len(shelters),
        "shifts_cancelled": len(shifts),
        "offers_cancelled": offers.count(),
    }
    per_shelter = {shelter.id: 0 for shelter in shelters}
    for shift in shifts:
        per_shelter[shift.shelter_id] += 1
    result = {
        "counts": counts,
        "shelter_names": [shelter.name for shelter in shelters],
        "shelters": [
            {"id": str(shelter.id), "name": shelter.name,
             "shifts_cancelled": per_shelter[shelter.id]}
            for shelter in shelters
        ],
    }
    if dry_run or not shelters:
        return result
    with transaction.atomic():
        # A grouped fixture shift detaches first, so a real linked
        # shelter is promoted/kept instead of pointing at a
        # cancelled primary (and vice versa).
        from apps.shifts.services import detach_shift

        for shift in shifts:
            if shift.is_linked or shift.linked_shifts.exists():
                detach_shift(shift)
        now = timezone.now()
        ShiftOffer.objects.filter(
            shift_id__in=shift_ids,
            status=ShiftOffer.Status.OFFERED).update(
                status=ShiftOffer.Status.CANCELLED, responded_at=now,
                replacement_requested_at=None, updated_at=now)
        ReplacementRequest.objects.filter(
            shift_id__in=shift_ids,
            status__in=[ReplacementRequest.Status.OPEN,
                        ReplacementRequest.Status.CLAIMED]).update(
                            status=ReplacementRequest.Status.CANCELLED,
                            updated_at=now)
        Shift.objects.filter(pk__in=shift_ids).update(
            status=Shift.Status.CANCELLED, primary_shift=None,
            group_basis="", updated_at=now)
        Shelter.objects.filter(pk__in=shelter_ids).update(
            is_active=False, updated_at=now)
    return result
