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


def display_name(raw, fallback="Volunteer family"):
    """Safe public display name for imported records.

    Phone-as-name must never render (it leaks the number), ~ push
    names lose the tilde, comma multi-person names join with &.
    """
    name = str(raw or "").strip()
    if not name or name.lower() in ("my family", "family", "unknown") \
            or _PHONE_LIKE.match(name):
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
