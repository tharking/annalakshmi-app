"""Telemetry Phase A ($0): ingest helpers, request-stats middleware,
and organizer dashboard aggregation.

Privacy contract (docs/privacy.md): hashed family id only; never
phone, name, email, payment handles, home address/ZIP, message
bodies, photos, shelter contact details, minor data, OTPs, or
tokens. Every stored string passes log_scrub.scrub_text; event
names and property keys are allowlists. Retention 90 days via the
cleanup_telemetry management command.
"""
import hashlib
import hmac
import re
import statistics
import time
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, F, Max, Min
from django.db.models.functions import Greatest
from django.utils import timezone

from .log_scrub import scrub_text
from .models import ClientError, RequestStat, TelemetryEvent

ALLOWED_EVENTS = {
    "app_open", "screen_view", "signup_started", "signup_completed",
    "invite_accepted", "invite_declined", "invite_skipped",
    "alternate_date_picked", "menu_set", "supply_claimed",
    "photo_uploaded", "otp_requested", "otp_verified",
    "ota_applied", "api_error", "push_registration",
}
# Only these property keys may be stored, values scrubbed + truncated.
ALLOWED_PROPERTY_KEYS = {"screen", "endpoint", "status", "source", "role"}
PLATFORMS = {"ios", "android", "web", ""}
_PHONE_SHAPED = re.compile(r"\+?\d[\d\s().-]{6,}\d")
RETENTION_DAYS = 90


def hashed_family_id(family):
    """HMAC of the family id; irreversible without the server secret."""
    if family is None:
        return ""
    return hmac.new(settings.SECRET_KEY.encode(),
                    f"telemetry-family:{family.id}".encode(),
                    hashlib.sha256).hexdigest()


def diagnostics_opted_out(user):
    """Server-side respect for the diagnostics opt-out consent."""
    member = getattr(user, "family_member", None)
    if member is None:
        return False
    from apps.families.models import Consent
    return Consent.objects.filter(
        member=member, kind=Consent.Kind.DIAGNOSTICS_OFF,
        granted=True).exists()


def rate_limited(kind, identity, limit, window_seconds=3600):
    """Fixed-window counter in cache (Redis in staging, locmem local)."""
    key = f"telemetry-rate:{kind}:{identity}"
    try:
        count = cache.get(key, 0)
        if count >= limit:
            return True
        cache.set(key, count + 1, timeout=window_seconds)
    except Exception:
        return False  # fail open: never block the app on telemetry
    return False


def _clean(value, max_length):
    return scrub_text(str(value or ""))[:max_length]


def _clean_identifier(value, max_length):
    """Structured fields (screen/endpoint/type): reject phone-shaped
    values outright instead of storing a scrubbed placeholder."""
    text = str(value or "").strip()
    if _PHONE_SHAPED.search(text) or "@" in text:
        return None
    return scrub_text(text)[:max_length]


_SAFE_META = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


def _clean_meta(value, max_length):
    """Version/build/OTA ids are structured identifiers: a UUID
    OTA id contains digit runs the phone scrubber would mangle
    (found in staging verification). Accept only a safe charset;
    anything else falls back to scrubbed free text."""
    text = str(value or "").strip()
    if _SAFE_META.match(text):
        return text[:max_length]
    return _clean(text, max_length)


def _client_meta(payload):
    platform = str(payload.get("platform") or "").lower()
    return {
        "app_version": _clean_meta(payload.get("app_version"), 40),
        "build_number": _clean_meta(payload.get("build_number"), 40),
        "ota_update_id": _clean_meta(payload.get("ota_update_id"), 120),
        "platform": platform if platform in PLATFORMS else "",
    }


def store_client_error(payload, family):
    """Validate + scrub + store one crash report. Returns row or None."""
    error_type = _clean_identifier(payload.get("error_type"), 120)
    screen = _clean_identifier(payload.get("screen"), 120)
    if not error_type or screen is None:
        return None
    return ClientError.objects.create(
        hashed_family_id=hashed_family_id(family),
        error_type=error_type,
        message=_clean(payload.get("message"), 2000),
        stack=_clean(payload.get("stack"), 8000),
        screen=screen,
        os_version=_clean(payload.get("os_version"), 40),
        **_client_meta(payload))


def store_telemetry_events(payloads, family):
    """Validate + scrub + store a batch. Returns (stored, rejected)."""
    rows, rejected = [], 0
    now = timezone.now()
    for payload in payloads:
        if not isinstance(payload, dict):
            rejected += 1
            continue
        event = str(payload.get("event") or "")
        screen = _clean_identifier(payload.get("screen"), 120)
        if event not in ALLOWED_EVENTS or screen is None:
            rejected += 1
            continue
        props, bad = {}, False
        raw_props = payload.get("properties") or {}
        if isinstance(raw_props, dict):
            for key, value in raw_props.items():
                if key not in ALLOWED_PROPERTY_KEYS:
                    continue  # silently drop non-allowlisted keys
                cleaned = _clean_identifier(value, 120)
                if cleaned is None:
                    bad = True
                    break
                props[key] = cleaned
        if bad:
            rejected += 1
            continue
        occurred = None
        raw_time = payload.get("occurred_at")
        if raw_time:
            try:
                from django.utils.dateparse import parse_datetime
                occurred = parse_datetime(str(raw_time))
                if occurred is not None:
                    if timezone.is_naive(occurred):
                        occurred = timezone.make_aware(occurred)
                    # Clamp clock skew: not future, not older than retention.
                    occurred = min(max(occurred,
                                       now - timedelta(days=RETENTION_DAYS)),
                                   now)
            except (ValueError, TypeError):
                occurred = None
        rows.append(TelemetryEvent(
            hashed_family_id=hashed_family_id(family), event=event,
            screen=screen or props.get("screen", ""), properties=props,
            occurred_at=occurred, **_client_meta(payload)))
    if rows:
        TelemetryEvent.objects.bulk_create(rows)
    return len(rows), rejected


# --- Request stats middleware -------------------------------------------

_HISTOGRAM = [(50, "bucket_le_50"), (100, "bucket_le_100"),
              (250, "bucket_le_250"), (500, "bucket_le_500"),
              (1000, "bucket_le_1000"), (2500, "bucket_le_2500")]


def record_request_stat(route, method, status, duration_ms):
    bucket = timezone.now().replace(minute=0, second=0, microsecond=0)
    field = next((name for bound, name in _HISTOGRAM
                  if duration_ms <= bound), "bucket_gt_2500")
    stat, _ = RequestStat.objects.get_or_create(
        bucket_start=bucket, route=route[:200], method=method,
        status=status)
    RequestStat.objects.filter(pk=stat.pk).update(
        count=F("count") + 1, total_ms=F("total_ms") + int(duration_ms),
        max_ms=Greatest("max_ms", int(duration_ms)),
        **{field: F(field) + 1})


class RequestStatsMiddleware:
    """Aggregated endpoint/status/duration only. No bodies, no query
    strings, route pattern (never concrete ids). Fail-open."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.monotonic()
        response = self.get_response(request)
        try:
            if request.path.startswith("/api/"):
                match = getattr(request, "resolver_match", None)
                route = (match.route if match and match.route
                         else "unmatched")
                record_request_stat(
                    route, request.method, response.status_code,
                    (time.monotonic() - start) * 1000)
        except Exception:
            pass
        return response


def _percentile_ms(stats, pct):
    """Approximate percentile from the duration histogram."""
    total = sum(s.count for s in stats)
    if not total:
        return None
    target, seen = total * pct / 100.0, 0
    bounds = [(50, "bucket_le_50"), (100, "bucket_le_100"),
              (250, "bucket_le_250"), (500, "bucket_le_500"),
              (1000, "bucket_le_1000"), (2500, "bucket_le_2500"),
              (None, "bucket_gt_2500")]
    for bound, field in bounds:
        seen += sum(getattr(s, field) for s in stats)
        if seen >= target:
            return bound  # None means ">2500"
    return None


def _rate(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


# --- Organizer dashboard aggregation ------------------------------------

def _weekly_active(w_since, w_until, show_test):
    qs = (TelemetryEvent.objects.filter(
        created_at__gte=w_since, created_at__lt=w_until)
        .exclude(hashed_family_id=""))
    if not show_test:
        from apps.families.models import Family

        test_hashes = [hashed_family_id(f) for f in
                       Family.objects.filter(is_demo=True)]
        if test_hashes:
            qs = qs.exclude(hashed_family_id__in=test_hashes)
    return qs.values("hashed_family_id").distinct().count()


def dashboard_payload(days=7, shelter_id=None, show_test=False):
    """Aggregates only; no per-person rows. Reconciles against the
    invite (ShiftOffer), Signup (Shift), NotificationLog, and
    OTPChallenge tables for the same window."""
    from apps.accounts.models import OTPChallenge
    from apps.communications.models import NotificationLog
    from apps.shifts.models import Shift, ShiftOffer, SignupInviteLinkRedemption

    days = 30 if int(days) >= 30 else 7
    now = timezone.now()
    since = now - timedelta(days=days)
    start_date = timezone.localdate() - timedelta(days=days - 1)

    offers = ShiftOffer.objects.filter(offered_at__gte=since)
    if not show_test:
        # Health stats exclude test families (#245) unless the
        # organizer's debug toggle is on.
        offers = offers.exclude(family__is_demo=True)
    shifts = Shift.objects.filter(
        date__gte=start_date, date__lte=timezone.localdate(),
        primary_shift__isnull=True).exclude(status=Shift.Status.CANCELLED)
    if shelter_id:
        offers = offers.filter(shift__shelter_id=shelter_id)
        shifts = shifts.filter(shelter_id=shelter_id)

    # Invite funnel by source.
    funnel = {}
    for source in ShiftOffer.Source.values:
        rows = offers.filter(source=source)
        accepted = rows.filter(status__in=["accepted", "completed"])
        durations = [
            (o.responded_at - o.offered_at).total_seconds() / 3600
            for o in accepted if o.responded_at]
        sent = rows.count()
        funnel[source] = {
            "sent": sent,
            "accepted": accepted.count(),
            "declined": rows.filter(status="declined").exclude(
                terminal_reason="skipped").count(),
            "skipped": rows.filter(terminal_reason="skipped").count(),
            "expired": rows.filter(status="expired").count(),
            "accept_rate": _rate(accepted.count(), sent),
            "median_time_to_accept_hours": (
                round(statistics.median(durations), 2) if durations else None),
        }
    total_sent = sum(f["sent"] for f in funnel.values())
    total_accepted = sum(f["accepted"] for f in funnel.values())
    all_durations = [
        (o.responded_at - o.offered_at).total_seconds() / 3600
        for o in offers.filter(status__in=["accepted", "completed"])
        if o.responded_at]

    # Signup fill by shelter (host / contributor / delivery).
    fill_by_shelter = []
    host_filled = delivery_filled = 0
    for shift in shifts.select_related("shelter").prefetch_related("offers__family"):
        accepted = [o for o in shift.offers.all()
                    if o.status in ("accepted", "completed")
                    and (show_test or not o.family.is_demo)]
        host = any(o.role in ("cook", "cook_delivery") for o in accepted)
        delivery = any(o.role in ("delivery", "cook_delivery")
                       for o in accepted)
        host_filled += host
        delivery_filled += delivery
        row = next((r for r in fill_by_shelter
                    if r["shelter_id"] == str(shift.shelter_id)), None)
        if row is None:
            row = {"shelter_id": str(shift.shelter_id),
                   "shelter_name": shift.shelter.name, "signups": 0,
                   "host_filled": 0, "delivery_filled": 0,
                   "contributors": 0}
            fill_by_shelter.append(row)
        row["signups"] += 1
        row["host_filled"] += host
        row["delivery_filled"] += delivery
        row["contributors"] += sum(
            1 for o in accepted if o.role == "contributor")
    signup_count = shifts.count()
    for row in fill_by_shelter:
        row["host_fill_rate"] = _rate(row["host_filled"], row["signups"])
        row["delivery_fill_rate"] = _rate(row["delivery_filled"],
                                          row["signups"])

    redemptions = SignupInviteLinkRedemption.objects.filter(
        created_at__gte=since)
    if not show_test:
        redemptions = redemptions.exclude(family__is_demo=True)
    if shelter_id:
        redemptions = redemptions.filter(link__shift__shelter_id=shelter_id)
    redemption_total = redemptions.count()

    # Client health + adoption.
    errors = ClientError.objects.filter(created_at__gte=since)
    events = TelemetryEvent.objects.filter(created_at__gte=since)
    if not show_test:
        # Telemetry rows carry only a hashed family id; recompute
        # the test families' hashes server-side and exclude them.
        from apps.families.models import Family

        test_hashes = [hashed_family_id(f) for f in
                       Family.objects.filter(is_demo=True)]
        if test_hashes:
            errors = errors.exclude(hashed_family_id__in=test_hashes)
            events = events.exclude(hashed_family_id__in=test_hashes)
    app_opens = events.filter(event="app_open").count()
    error_count = errors.count()
    top_errors = list(errors.values(
        "error_type", "screen", "build_number", "ota_update_id").annotate(
        count=Count("id"), first_seen=Min("created_at"),
        last_seen=Max("created_at")).order_by("-count")[:10])
    for row in top_errors:
        row["first_seen"] = row["first_seen"].isoformat()
        row["last_seen"] = row["last_seen"].isoformat()
    versions = list(events.exclude(app_version="").values(
        "app_version", "build_number", "ota_update_id").annotate(
        count=Count("id"),
        families=Count("hashed_family_id", distinct=True),
    ).order_by("-count")[:10])
    latest_version = versions[0]["app_version"] if versions else ""
    stale = events.exclude(app_version__in=["", latest_version]).values(
        "hashed_family_id").distinct().count() if latest_version else 0
    weekly_active = []
    for week in range(4):
        w_since = now - timedelta(days=7 * (week + 1))
        w_until = now - timedelta(days=7 * week)
        weekly_active.append({
            "week_start": w_since.date().isoformat(),
            "active_families": _weekly_active(
                w_since, w_until, show_test)})

    # API stats from aggregated request rows.
    stats = list(RequestStat.objects.filter(bucket_start__gte=since))
    api_total = sum(s.count for s in stats)
    api_5xx = sum(s.count for s in stats if s.status >= 500)

    # WhatsApp + OTP health (aggregates; bodies/phones never read).
    whatsapp = {}
    notif_qs = NotificationLog.objects.filter(created_at__gte=since)
    if not show_test:
        from apps.core.utils import is_fictional_phone

        notif_ids = [row_id for row_id, phone in notif_qs.values_list(
            "id", "phone") if not is_fictional_phone(phone)]
        notif_qs = notif_qs.filter(id__in=notif_ids)
    for row in notif_qs.values(
            "template", "status").annotate(count=Count("id")):
        bucket = whatsapp.setdefault(row["template"], {
            "sent": 0, "failed": 0, "blocked": 0, "queued": 0, "dev": 0})
        if row["status"] in bucket:
            bucket[row["status"]] += row["count"]
    otp_qs = OTPChallenge.objects.filter(created_at__gte=since)
    if not show_test:
        from apps.core.utils import is_fictional_phone

        otp_ids = [row_id for row_id, phone in otp_qs.values_list(
            "id", "phone") if not is_fictional_phone(phone)]
        otp_qs = otp_qs.filter(id__in=otp_ids)
    otp_requested = otp_qs.count()
    otp_verified = otp_qs.filter(consumed_at__isnull=False).count()

    return {
        "range_days": days,
        "shelter_id": str(shelter_id) if shelter_id else None,
        "cards": {
            "crash_free_pct": (round(max(0.0, 1 - error_count / app_opens)
                                     * 100, 2) if app_opens else None),
            "js_error_count": error_count,
            "app_open_count": app_opens,
            "api_p50_ms": _percentile_ms(stats, 50),
            "api_p95_ms": _percentile_ms(stats, 95),
            "api_5xx_rate": _rate(api_5xx, api_total),
            "api_request_count": api_total,
            "invite_accept_rate": _rate(total_accepted, total_sent),
            "median_time_to_accept_hours": (
                round(statistics.median(all_durations), 2)
                if all_durations else None),
            "signup_fill_rate": _rate(host_filled, signup_count),
            "host_fill_rate": _rate(host_filled, signup_count),
            "delivery_fill_rate": _rate(delivery_filled, signup_count),
        },
        "invite_funnel_by_source": funnel,
        "signup_fill_by_shelter": fill_by_shelter,
        "signup_count": signup_count,
        "alternate_date": {
            "offers_alternate_taken": offers.filter(
                terminal_reason="alternate_taken").count(),
            "telemetry_picked": events.filter(
                event="alternate_date_picked").count(),
        },
        "generic_link": {
            "redemption_attempts": redemption_total,
            "accepted": redemptions.filter(outcome="accepted").count(),
            "redemption_rate": _rate(
                redemptions.filter(outcome="accepted").count(),
                redemption_total),
        },
        "health": {
            # Live DB/migration/WhatsApp-config state is /healthz/;
            # cron last-run is not recorded server-side yet, so it is
            # reported honestly instead of inferred from sends.
            "healthz": "/healthz/",
            "cron_jobs": {
                "reminders_0800": "not_tracked",
                "auto_scheduling_0830": "not_tracked",
                "telemetry_cleanup": "cleanup_telemetry command",
            },
            "whatsapp_by_template": whatsapp,
            "otp": {"requested": otp_requested, "verified": otp_verified,
                    "success_rate": _rate(otp_verified, otp_requested)},
        },
        "adoption": {
            "active_families_per_week": weekly_active,
            "build_ota_distribution": versions,
            "stale_version_families": stale,
        },
        "top_js_errors": top_errors,
        "retention_days": RETENTION_DAYS,
    }


def cleanup_old_telemetry(days=RETENTION_DAYS):
    cutoff = timezone.now() - timedelta(days=days)
    deleted = {}
    for model in (ClientError, TelemetryEvent, RequestStat):
        field = "bucket_start" if model is RequestStat else "created_at"
        deleted[model.__name__] = model.objects.filter(
            **{f"{field}__lt": cutoff}).delete()[0]
    return deleted
