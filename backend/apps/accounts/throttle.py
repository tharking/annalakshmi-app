"""OTP abuse throttle by IP and device (issue #4 Phase 0).

Per-phone cooldown/attempt limits already exist in services.py.
This adds fixed-window cache limits so one source cannot spray
codes across many numbers: per IP, per IP+phone, and per device
header (X-Device-Id, when the client sends one) + phone.
Identifiers are hashed; raw IPs/phones never enter cache keys.
REMOTE_ADDR only: X-Forwarded-For is spoofable off-proxy.
"""
import hashlib

from django.conf import settings
from django.core.cache import cache


def _hit(bucket, identifier, limit, window):
    digest = hashlib.sha256(identifier.encode()).hexdigest()[:24]
    key = f"otp-throttle:{bucket}:{digest}"
    try:
        count = cache.incr(key)
    except ValueError:
        if cache.add(key, 1, timeout=window):
            count = 1
        else:
            try:
                count = cache.incr(key)
            except ValueError:
                count = 1
    return count > limit


def otp_rate_limited(request, phone=""):
    """True when this OTP request/verify should get a 429."""
    if not getattr(settings, "OTP_IP_THROTTLE_ENABLED", True):
        return False
    window = settings.OTP_IP_THROTTLE_WINDOW_SECONDS
    ip = request.META.get("REMOTE_ADDR", "") or "unknown"
    if _hit("ip", ip, settings.OTP_IP_THROTTLE_LIMIT, window):
        return True
    if phone and _hit("ip-phone", f"{ip}:{phone}",
                      settings.OTP_IP_PHONE_THROTTLE_LIMIT, window):
        return True
    device = request.headers.get("X-Device-Id", "").strip()
    if device and _hit("device-phone", f"{device}:{phone}",
                       settings.OTP_DEVICE_THROTTLE_LIMIT, window):
        return True
    return False
