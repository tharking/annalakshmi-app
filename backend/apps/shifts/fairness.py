"""Fairness data shown at assign time (organizer decision surfaces).

One shape everywhere a coordinator picks/approves a family — the
program volunteer pool (assign), a Sunday's asks to serve, a
shelter's mapped volunteers, the waitlist, and a claimed
replacement:

    {
      "last_served": "2026-11-29" | null,   # verified service only
      "services_last_12m": 2,               # rolling 365 days
      "services_12m": 2,                    # alias of the above
      "days_since_last_served": 23 | null,
      "never_served": false,
      "target_services_per_year": 3,
      "has_upcoming_accepted_shift": false,
      "distance": { ... } | null,           # null: no shelter context
    }

Counts mirror services.rank_families exactly (verified
ServiceRecords, rolling 365 days) so what the organizer sees is
what auto-scheduling ranked by. There are no coordinates anywhere
in the system, so distance is the area/city proxy fair scheduling
already uses — never a fabricated km figure (`distance_km` is
always null until real coordinates exist).
"""
from datetime import timedelta

from django.db.models import Count, Max, Q
from django.utils import timezone

from .models import ServiceRecord, ShiftOffer


def _norm(value):
    return " ".join(str(value or "").split()).lower()


def distance_proxy(family, shelter):
    """Area/city distance proxy between a family and a shelter.

    None when there is no shelter in context (e.g. the program-wide
    assign pool without ?shelter=). Otherwise a dict whose
    same_area/same_city are null when either side is blank
    (unknown, not "far")."""
    if shelter is None:
        return None
    fam_area, sh_area = _norm(family.area), _norm(shelter.area)
    fam_city, sh_city = _norm(family.city), _norm(shelter.city)
    same_area = (fam_area == sh_area) if fam_area and sh_area else None
    same_city = (fam_city == sh_city) if fam_city and sh_city else None
    if same_area:
        basis, label = "area", f"Same area ({shelter.area})"
    elif same_city:
        basis, label = "city", f"Same city ({shelter.city})"
    elif same_area is False or same_city is False:
        basis = "area" if same_area is not None else "city"
        label = (f"Different area ({family.area or family.city})"
                 if family.area or family.city else "Different area")
    else:
        basis, label = None, "Area unknown"
    return {
        "basis": basis,
        "label": label,
        "same_area": same_area,
        "same_city": same_city,
        "family_area": family.area or "",
        "family_city": family.city or "",
        "shelter_id": str(shelter.id),
        "shelter_name": shelter.name,
        "shelter_area": shelter.area or "",
        "shelter_city": shelter.city or "",
        "prefers_this_shelter": bool(
            family.preferred_shelter_id
            and family.preferred_shelter_id == shelter.id),
        # No coordinates are stored; do not invent a distance.
        "distance_km": None,
    }


def fairness_for_families(families, shelter=None, today=None):
    """{family_id: fairness dict} for an iterable of Family rows.

    Bulk: two queries total regardless of pool size (service stats
    + upcoming accepted shifts). `shelter` may be one shelter for
    every family, or a {family_id: shelter} mapping (waitlist rows
    each wait for a different shelter); missing/None shelter means
    distance is null for that family."""
    families = list(families)
    today = today or timezone.localdate()
    since = today - timedelta(days=365)
    ids = [f.id for f in families]
    stats = {}
    upcoming = set()
    if ids:
        rows = (ServiceRecord.objects.filter(family_id__in=ids, verified=True)
                .values("family_id")
                .annotate(last_served=Max("service_date"),
                          services_12m=Count(
                              "id", filter=Q(service_date__gte=since))))
        stats = {r["family_id"]: r for r in rows}
        upcoming = set(ShiftOffer.objects.filter(
            family_id__in=ids, status=ShiftOffer.Status.ACCEPTED,
            shift__date__gte=today).exclude(
            shift__status__in=["cancelled", "completed"]).values_list("family_id", flat=True))
    out = {}
    for fam in families:
        row = stats.get(fam.id, {})
        last = row.get("last_served")
        services = row.get("services_12m") or 0
        fam_shelter = shelter.get(fam.id) if isinstance(shelter, dict) \
            else shelter
        out[fam.id] = {
            "last_served": last.isoformat() if last else None,
            "services_last_12m": services,
            "services_12m": services,
            "days_since_last_served": (today - last).days if last else None,
            "never_served": last is None,
            "target_services_per_year": fam.target_services_per_year,
            "has_upcoming_accepted_shift": fam.id in upcoming,
            "distance": distance_proxy(fam, fam_shelter),
        }
    return out


def fairness_for_family(family, shelter=None, today=None):
    if family is None:
        return None
    return fairness_for_families([family], shelter=shelter, today=today)[family.id]


def fairness_from_context(serializer, family, shelter=None):
    """Serializer helper: use the view's bulk map when provided
    (context["fairness_by_family"]), else compute for this one row
    (detail/single-object responses). A bulk entry is only reused
    when its distance context matches the shelter asked for, so a
    pool computed for one shelter never leaks into another."""
    if family is None:
        return None
    bulk = serializer.context.get("fairness_by_family") or {}
    entry = bulk.get(family.id)
    if entry is not None:
        entry_shelter_id = (entry.get("distance") or {}).get("shelter_id")
        wanted = str(shelter.id) if shelter is not None else None
        if entry_shelter_id == wanted:
            return entry
    return fairness_for_family(family, shelter=shelter)
