import re


def normalize_phone(raw):
    """Normalize to +<digits>. Accepts 4259796969, (425) 979-6969, +1..., 91..."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 10:  # bare US number
        digits = "1" + digits
    return "+" + digits if digits else ""


def mask_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    return ("***-***-" + digits[-4:]) if len(digits) >= 4 else "***"


_PHONE_LIKE = re.compile(r"^\+?[\d\s().-]{7,}$")

# Auto-created one-person families (OTP signup) and imported rows can
# carry these instead of a real name. They must never reach a
# thank-you post, and onboarding must prompt for the real name.
PLACEHOLDER_FAMILY_NAMES = {"my family", "family", "unknown", "me", ""}
PLACEHOLDER_PERSON_NAMES = {"me", "myself", "primary member", "unknown", ""}


def is_placeholder_family_name(name):
    return str(name or "").strip().lower() in PLACEHOLDER_FAMILY_NAMES


def is_placeholder_person_name(name):
    return str(name or "").strip().lower() in PLACEHOLDER_PERSON_NAMES


def display_name(raw, fallback="Volunteer family"):
    """Safe public display name for imported records.

    Phone-as-name must never render (it leaks the number), ~ push
    names lose the tilde, comma multi-person names join with &.
    """
    name = str(raw or "").strip()
    if is_placeholder_family_name(name) or _PHONE_LIKE.match(name):
        return fallback
    parts = []
    for part in name.split(","):
        part = part.strip().lstrip("~").strip()
        if part and not _PHONE_LIKE.match(part):
            parts.append(part)
    if not parts:
        return fallback
    if len(parts) == 1:
        return parts[0]
    return " & ".join(parts[:-1]) + f" & {parts[-1]}" if len(parts) > 2 else " & ".join(parts)
