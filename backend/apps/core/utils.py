import re


def public_media_url(url):
    """Absolute URL for an uploaded-media path.

    Local storage yields relative /media/... URLs, which native
    apps cannot load and the web SPA fallback swallows as HTML.
    Anchor them at PUBLIC_BASE_URL (the backend origin)."""
    url = str(url or "")
    if not url or url.startswith(("http://", "https://")):
        return url
    from django.conf import settings
    base = str(getattr(settings, "PUBLIC_BASE_URL", "") or "").rstrip("/")
    return f"{base}/{url.lstrip('/')}" if base else url


def adult_avatar_url(user):
    """Uploaded profile picture of an adult login, else None.

    Minors have no login; if the member row linked to this user
    is flagged minor, never show a picture (privacy hard rule).
    """
    if user is None or not getattr(user, "profile_picture", None):
        return None
    member = getattr(user, "family_member", None)
    if member is not None and getattr(member, "is_minor", False):
        return None
    if member is not None and member.consents.filter(
            kind="hide_profile_picture", granted=True).exists():
        return None
    return public_media_url(user.profile_picture.url)


def family_avatar_url(family):
    """Family bubble picture: primary adult's upload preferred,
    else any adult member's upload. Minors never contribute."""
    if family is None:
        return None
    cached = getattr(family, "_prefetched_objects_cache", {}).get(
        "members")
    if cached is not None:
        members = list(cached)
    else:
        members = list(
            family.members.select_related("user").all())
    adults = [m for m in members if not m.is_minor]
    adults.sort(key=lambda m: (not m.is_primary, m.name or ""))
    for member in adults:
        url = adult_avatar_url(getattr(member, "user", None))
        if url:
            return url
    return None


def photo_public_url(photo):
    """Display URL for a Photo: uploaded file first, else link."""
    if getattr(photo, "image", None):
        return public_media_url(photo.image.url)
    return getattr(photo, "image_url", "") or ""


def normalize_phone(raw):
    """Normalize to +<digits>. Accepts 4259796969, (425) 979-6969, +1..., 91..."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.startswith("00"):  # international dialling prefix
        digits = digits[2:]
    if len(digits) == 10:  # bare US number
        digits = "1" + digits
    return "+" + digits if digits else ""


def phone_hash(raw):
    """Stable hash of a normalized phone, for invite binding:
    the invite stores this, never the number itself. Format and
    country-code insensitive via normalize_phone."""
    import hashlib
    normalized = normalize_phone(raw)
    if not normalized:
        return ""
    return hashlib.sha256(
        f"annalakshmi-invite:{normalized}".encode()).hexdigest()


def is_test_phone(phone):
    """Fictional NANP test number: +1 <area> 555-01XX.

    555-0100..555-0199 are reserved for fictional use, so these
    numbers can never belong to a real person."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 10:
        digits = "1" + digits
    return bool(re.fullmatch(r"1\d{3}55501\d{2}", digits))


def is_fictional_phone(phone):
    """Number that can never belong to a real person, in any
    environment: NANP 555-01XX, plus the seed's +1 555-010-xxxx
    range. Unlike is_test_number this ignores the organizer test
    list and the environment, so it is safe for deciding a family
    is a test fixture (a real family may be on the test list; it
    cannot hold only fictional numbers)."""
    if is_test_phone(phone):
        return True
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 10:
        digits = "1" + digits
    return bool(re.fullmatch(r"1555010\d{4}", digits))


def test_numbers_enabled():
    """Fictional-pattern test numbers: staging/local only."""
    from django.conf import settings
    if getattr(settings, "APP_ENVIRONMENT", "") in ("beta", "production"):
        return False
    return bool(settings.DEBUG
                or getattr(settings, "APP_ENVIRONMENT", "")
                in ("staging", "local", "test", ""))


def is_listed_test_phone(phone, program=None):
    """On the organizer-controlled explicit test list (any program
    when program is None). This is the ONLY test-number path in
    production."""
    normalized = normalize_phone(phone)
    if program is not None:
        return normalized in [normalize_phone(n) for n in
                              (program.test_phone_numbers or [])]
    from apps.programs.models import Program
    return any(normalized in [normalize_phone(n) for n in
                              (numbers or [])]
               for numbers in Program.objects.values_list(
                   "test_phone_numbers", flat=True))


def is_test_number(phone, program=None):
    """Prefilled code + no WhatsApp: listed numbers everywhere
    (organizer-controlled), fictional 555-01XX pattern in
    staging/local only."""
    if is_listed_test_phone(phone, program):
        return True
    return is_test_phone(phone) and test_numbers_enabled()


def mask_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    return ("***-***-" + digits[-4:]) if len(digits) >= 4 else "***"


_PHONE_LIKE = re.compile(r"^\+?[\d\s().-]{7,}$")

# Auto-created one-person families (OTP signup) and imported rows can
# carry these instead of a real name. They must never reach a
# thank-you post, and onboarding must prompt for the real name.
PLACEHOLDER_FAMILY_NAMES = {"my family", "family", "unknown", "me", ""}
PLACEHOLDER_PERSON_NAMES = {"me", "myself", "primary member", "unknown", ""}


_MASKED_NAME = re.compile(r"^[•·.*\s-]*\d{0,4}$")


def is_masked_name(name):
    """Masked imports ("•••", "•••1234") are not real names: they
    read as broken in captions/cards and must prompt for the real
    name like other placeholders."""
    text = str(name or "").strip()
    return bool(text) and ("•" in text or "*" in text) \
        and bool(_MASKED_NAME.match(text))


def is_placeholder_family_name(name):
    return str(name or "").strip().lower() in PLACEHOLDER_FAMILY_NAMES \
        or is_masked_name(name)


def is_placeholder_person_name(name):
    return str(name or "").strip().lower() in PLACEHOLDER_PERSON_NAMES \
        or is_masked_name(name)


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
        if part and not _PHONE_LIKE.match(part) \
                and not is_masked_name(part):
            parts.append(part)
    if not parts:
        return fallback
    if len(parts) == 1:
        return parts[0]
    return " & ".join(parts[:-1]) + f" & {parts[-1]}" if len(parts) > 2 else " & ".join(parts)
