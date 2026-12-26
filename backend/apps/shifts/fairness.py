"""Fairness data shown at assign time (organizer decision surfaces).

One shape everywhere a coordinator picks/approves a family — the
program volunteer pool (assign), a Signup's asks to serve, a
shelter's mapped volunteers and a claimed
replacement:

    {
      "last_served": "2026-11-29" | null,   # verified service only
      "services_last_12m": 2,               # rolling 365 days
      "services_12m": 2,                    # alias of the above
      "days_since_last_served": 23 | null,
      "never_served": false,
      "target_services_per_year": 3,
      "has_upcoming_accepted_shift": false,
      "prefers_this_shelter": false,        # vs the shelter in context
    }

Counts mirror services.rank_families exactly (verified
ServiceRecords, rolling 365 days) so what the organizer sees is
what auto-scheduling ranked by. There is no family location or
distance signal: families carry no city/area, so the only
shelter-specific signal is whether this shelter is the family's
preferred (main) shelter. Without a shelter in context
``prefers_this_shelter`` is false.
"""
from datetime import timedelta

from django.db.models import Count, Max, Q
from django.utils import timezone

from .models import ServiceRecord, ShiftOffer


def _prefers_this_shelter(family, shelter):
    return bool(shelter is not None
                and family.preferred_shelter_id
                and family.preferred_shelter_id == shelter.id)


def fairness_for_families(families, shelter=None, today=None):
    """{family_id: fairness dict} for an iterable of Family rows.

    Bulk: two queries total regardless of pool size (service stats
    + upcoming accepted shifts). `shelter` may be one shelter for
    every family, or a {family_id: shelter} mapping (rows
    each wait for a different shelter); missing/None shelter means
    prefers_this_shelter is false for that family."""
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
            "prefers_this_shelter": _prefers_this_shelter(fam, fam_shelter),
        }
    return out


def fairness_for_family(family, shelter=None, today=None):
    if family is None:
        return None
    return fairness_for_families([family], shelter=shelter, today=today)[family.id]


def fairness_from_context(serializer, family, shelter=None):
    """Serializer helper: use the view's bulk map when provided
    (context["fairness_by_family"]), else compute for this one row
    (detail/single-object responses). The bulk service stats are
    shelter-independent, so they are always reused;
    prefers_this_shelter is recomputed against the shelter asked
    for, so a pool computed for one shelter never leaks into
    another."""
    if family is None:
        return None
    bulk = serializer.context.get("fairness_by_family") or {}
    entry = bulk.get(family.id)
    if entry is not None:
        return {**entry,
                "prefers_this_shelter": _prefers_this_shelter(family, shelter)}
    return fairness_for_family(family, shelter=shelter)
