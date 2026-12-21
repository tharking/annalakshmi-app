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

from apps.core.utils import display_name
from apps.shifts.models import ServiceRecord

from .models import RecognitionPost

PLATINUM_COUNT, GOLD_COUNT = 5, 10


def award_rankings(shelter=None, today=None, program=None):
    today = today or timezone.localdate()
    since = today - timedelta(days=365)
    qs = ServiceRecord.objects.filter(verified=True, service_date__gte=since,
                                      service_date__lte=today)
    if shelter is not None:
        qs = qs.filter(shelter=shelter)
        program = program or shelter.program
    if program is not None:
        # Awards are per program: only service at its shelters counts.
        qs = qs.filter(shelter__program=program)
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
            "family_name": display_name(row["family__name"]), "services_last_12m": row["services"],
            "meals_served": row["meals"] or 0, "last_served": row["last_served"],
            "tier": tier,
        })
    return result


def generate_recognition_posts(shelter=None, publish=False, program=None):
    """Draft one post per award tier present (coordinator reviews, then publishes).

    Every post carries the public signup link so social readers can join.
    Only family names appear: no phone/DOB/social IDs are ever put in a post
    (tagging happens on the social platform only with member consent).
    """
    program = program or (shelter.program if shelter else None)
    rankings = award_rankings(shelter=shelter, program=program)
    shelter_name = shelter.name if shelter else (
        f"all {program.name} shelters" if program else "all our shelters")
    # Signup link carries the program (and shelter) so joiners land
    # in the right program.
    signup_url = (program.signup_url(shelter.slug if shelter else None)
                  if program else settings.PUBLIC_SIGNUP_URL)
    posts = []
    for tier, label in [("platinum", "Platinum"), ("gold", "Gold"), ("silver", "Silver")]:
        group = [r for r in rankings if r["tier"] == tier]
        if not group:
            continue
        names = " · ".join(r["family_name"] for r in group)
        body = (f"With gratitude to our {label} families at {shelter_name} over the "
                f"last 12 months: {names}. Thank you for cooking and delivering with "
                f"love. Want your family to serve 2-3 Sundays a year? Sign up here: "
                f"{signup_url}")
        post = RecognitionPost.objects.create(
            title=f"{label} families — {shelter_name}", body=body, shelter=shelter,
            program=program, award_tier=tier, signup_url=signup_url,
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
    social_tagging consent AND whose social ID is verified (confirmed
    by the person themselves — a supervisor-supplied ID is never
    tagged). No consent or unverified ID, no tag; minors never
    tagged. Award-tier posts have no single family, so no tags.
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
        if not getattr(member, f"{field}_verified", False):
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

    if post.status not in (RecognitionPost.Status.APPROVED,
                           RecognitionPost.Status.PUBLISHED):
        # Approval gate: drafts/rejected posts never reach a provider,
        # whatever the channel switches say.
        return [SocialPostResult(channel, "skipped_not_approved",
                                 error="Post must be approved by the shelter "
                                       "organizer first.")
                for channel in channels]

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
    program = post.program or (post.shelter.program if post.shelter_id else None)
    results = []
    for channel in channels:
        provider = get_social_provider(channel, program=program)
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


def birthday_wishes_due(today=None, program=None):
    """Members due a birthday wish today: verified DOB only.

    Supervisor-supplied (unverified) DOBs are skipped until the person
    claims and confirms their own details; minors and members without
    birthday consent are skipped too. Month/day only — the year is
    never exposed. Returns [{member_id, family_id, name, month, day}].
    """
    from apps.families.models import FamilyMember

    today = today or timezone.localdate()
    qs = FamilyMember.objects.filter(
        date_of_birth__isnull=False, date_of_birth_verified=True,
        date_of_birth__month=today.month, date_of_birth__day=today.day,
        consents__kind="birthday", consents__granted=True,
    ).select_related("family").distinct()
    if program is not None:
        qs = qs.filter(
            family__program_memberships__program=program,
            family__program_memberships__status="active").distinct()
    return [{"member_id": str(m.id), "family_id": str(m.family_id),
             "name": m.name, "month": today.month, "day": today.day}
            for m in qs if not m.is_minor]
