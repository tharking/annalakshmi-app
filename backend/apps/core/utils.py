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
