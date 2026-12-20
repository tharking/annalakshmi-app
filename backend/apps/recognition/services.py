"""Award ranking: per shelter, rolling last 12 months of verified service.

Top 5 families = Platinum, next 10 = Gold, the rest (with >=1 service) =
Silver. Cooking-party joins count exactly like cook+delivery (they are
ServiceRecords too). Ties break by most recent service, then name, so the
ranking is deterministic and explainable.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, Sum
from django.utils import timezone

from apps.shifts.models import ServiceRecord

from .models import RecognitionPost

PLATINUM_COUNT, GOLD_COUNT = 5, 10


def award_rankings(shelter=None, today=None):
    today = today or timezone.localdate()
    since = today - timedelta(days=365)
    qs = ServiceRecord.objects.filter(verified=True, service_date__gte=since,
                                      service_date__lte=today)
    if shelter is not None:
        qs = qs.filter(shelter=shelter)
    rows = (qs.values("family_id", "family__name")
            .annotate(services=Count("id"), meals=Sum("meals_served"),
                      last_served=Max("service_date"))
            .order_by("-services", "-last_served", "family__name"))
    result = []
    for i, row in enumerate(rows):
        tier = ("platinum" if i < PLATINUM_COUNT
                else "gold" if i < PLATINUM_COUNT + GOLD_COUNT else "silver")
        result.append({
            "rank": i + 1, "family_id": str(row["family_id"]),
            "family_name": row["family__name"], "services_last_12m": row["services"],
            "meals_served": row["meals"] or 0, "last_served": row["last_served"],
            "tier": tier,
        })
    return result


def generate_recognition_posts(shelter=None, publish=False):
    """Draft one post per award tier present (coordinator reviews, then publishes).

    Every post carries the public signup link so social readers can join.
    Only family names appear: no phone/DOB/social IDs are ever put in a post
    (tagging happens on the social platform only with member consent).
    """
    rankings = award_rankings(shelter=shelter)
    shelter_name = shelter.name if shelter else "all our shelters"
    posts = []
    for tier, label in [("platinum", "Platinum"), ("gold", "Gold"), ("silver", "Silver")]:
        group = [r for r in rankings if r["tier"] == tier]
        if not group:
            continue
        names = ", ".join(r["family_name"] for r in group)
        body = (f"With gratitude to our {label} families at {shelter_name} over the "
                f"last 12 months: {names}. Thank you for cooking and delivering with "
                f"love. Want your family to serve 2-3 Sundays a year? Sign up here: "
                f"{settings.PUBLIC_SIGNUP_URL}")
        post = RecognitionPost.objects.create(
            title=f"{label} families — {shelter_name}", body=body, shelter=shelter,
            award_tier=tier, signup_url=settings.PUBLIC_SIGNUP_URL,
            period_start=timezone.localdate() - timedelta(days=365),
            period_end=timezone.localdate(),
            status=RecognitionPost.Status.PUBLISHED if publish
            else RecognitionPost.Status.DRAFT,
            published_at=timezone.now() if publish else None)
        posts.append(post)
    return posts
