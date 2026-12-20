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


def consented_tags(post, channel):
    """Social IDs that may be tagged for this post on this channel.

    Only adult members of the post's family who explicitly granted
    social_tagging consent. No consent, no tag; minors never tagged.
    Award-tier posts have no single family, so they carry no tags.
    """
    if not post.family_id:
        return []
    field = "facebook_id" if channel == "facebook" else "instagram_id"
    tags = []
    members = post.family.members.prefetch_related("consents")
    for member in members:
        social_id = getattr(member, field, "")
        if not social_id or member.is_minor:
            continue
        if any(c.kind == "social_tagging" and c.granted for c in member.consents.all()):
            tags.append(social_id)
    return tags


def publish_recognition_post(post, channels=("facebook", "instagram")):
    """Attempt social posting for a draft; safe by default.

    With posting disabled (the default) every channel reports
    skipped_disabled and the post stays a draft for manual posting.
    In dry-run mode posts are only logged. The post is marked
    published only when at least one channel actually posts live.
    Returns a list of SocialPostResult.
    """
    from apps.communications.social import SocialPostResult, get_social_provider

    image_url = None
    if post.photo_id and getattr(post.photo, "image_url", ""):
        image_url = post.photo.image_url
    elif post.photo_id and getattr(post.photo, "image", None):
        try:
            url = post.photo.image.url
            image_url = url if url.startswith("http") else (
                f"{settings.PUBLIC_BASE_URL}{url}")
        except (ValueError, AttributeError):
            image_url = None
    results = []
    for channel in channels:
        provider = get_social_provider(channel)
        if provider is None:
            results.append(SocialPostResult(channel, "skipped_disabled"))
            continue
        results.append(provider.post(
            post.body, image_url=image_url,
            link=post.signup_url or settings.PUBLIC_SIGNUP_URL,
            tags=consented_tags(post, channel)))
    if any(r.status == "posted" for r in results):
        post.status = RecognitionPost.Status.PUBLISHED
        post.published_at = timezone.now()
        post.save(update_fields=["status", "published_at", "updated_at"])
    return results
