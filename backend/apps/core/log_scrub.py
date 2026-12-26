"""PII scrubbing for log lines (issue #4 Phase 0).

Logs must never carry phone numbers, message bodies, OTP codes,
emails, or tokens. Callers should prefer logging counts/lengths;
scrub_text is the belt-and-braces for free-text fields.
"""
import re

_PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_BEARER = re.compile(r"(?i)bearer\s+\S+")
_CODE = re.compile(r"(?i)\b(code|otp|token|secret|password)\b\s*[:=]?\s*\S+")


def scrub_text(value):
    text = str(value or "")
    text = _BEARER.sub("Bearer [redacted]", text)
    text = _CODE.sub(lambda m: f"{m.group(1)}=[redacted]", text)
    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub("[phone]", text)
    return text
