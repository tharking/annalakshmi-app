"""Secure action links for phone-only (non-user) volunteers.

Token: 256-bit urlsafe secret in the URL path; only SHA-256 hash at
rest. Lookup by hash; invalid/expired/revoked/wrong-scope all return
the same generic 404 (no enumeration). Expiry aligns to the service
date + 3 days. Rate limited per token + IP via the Django cache.
"""
import hashlib
import secrets
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .models import VolunteerActionToken

ALL_ACTIONS = list(VolunteerActionToken.Action.values)
RATE_LIMIT_PER_MINUTE = 60


def _hash(raw_token):
    return hashlib.sha256(raw_token.encode()).hexdigest()


# Shared with simulation links (apps.shifts.simulation), which reuse
# this token model, hashing, expiry/revoke and rate limiting.
hash_token = _hash


def create_action_link(family, party=None, shift=None, actions=None,
                       created_by=None, program=None):
    """Create a token; returns (token_obj, raw_token, url). Raw token
    exists only in the returned URL — never stored or logged server-side
    except inside the WhatsApp message body sent to the volunteer."""
    if party is not None and shift is None:
        shift = party.shift
    if program is None:
        program = (party.program if party else
                   shift.shelter.program if shift else None)
    service_date = (party.date if party else
                    shift.date if shift else timezone.localdate())
    expires = timezone.make_aware(
        datetime.combine(service_date + timedelta(days=3), time(23, 59)))
    if expires <= timezone.now():
        expires = timezone.now() + timedelta(days=3)
    raw = secrets.token_urlsafe(32)
    token = VolunteerActionToken.objects.create(
        family=family, program=program, party=party, shift=shift,
        token_hash=_hash(raw), actions=list(actions or ALL_ACTIONS),
        expires_at=expires, created_by=created_by)
    url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/party/{raw}/"
    return token, raw, url


def resolve_action_token(raw_token, action=None):
    """Valid token for this action, or None (caller returns generic 404)."""
    if not raw_token or len(raw_token) > 200:
        return None
    token = VolunteerActionToken.objects.select_related(
        "family", "program", "party__host_family", "party__shift__shelter",
        "shift__shelter__program").filter(
        token_hash=_hash(raw_token), kind="").first()
    if token is None or not token.is_valid:
        return None
    if action is not None and action not in (token.actions or []):
        return None
    return token


def record_use(token):
    token.last_used_at = timezone.now()
    token.use_count += 1
    token.save(update_fields=["last_used_at", "use_count", "updated_at"])


def rate_limited(request, raw_token):
    """Fixed-window limit per token+IP. Returns True if over limit."""
    ip = request.META.get("REMOTE_ADDR", "")
    key = f"action-link:{_hash(raw_token)[:16]}:{ip}"
    try:
        count = cache.incr(key)
    except ValueError:
        cache.add(key, 1, timeout=60)
        count = 1
    return count > RATE_LIMIT_PER_MINUTE


def family_has_login(family):
    return family.members.filter(user__isnull=False).exists()
