"""OTP lifecycle: request (cooldown + hashed code) and verify (attempt limit)."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.communications.providers import send_whatsapp
from apps.core.utils import normalize_phone

from .models import OTPChallenge, User


class OTPError(Exception):
    def __init__(self, message, status=400, retry_after=None):
        super().__init__(message)
        self.message, self.status, self.retry_after = message, status, retry_after


def request_otp(raw_phone, purpose="login"):
    phone = normalize_phone(raw_phone)
    if len(phone) < 8:
        raise OTPError("Enter a valid mobile number.")
    latest = OTPChallenge.objects.filter(phone=phone, purpose=purpose).first()
    cooldown = settings.OTP_RESEND_COOLDOWN_SECONDS
    if latest and (timezone.now() - latest.created_at).total_seconds() < cooldown:
        wait = int(cooldown - (timezone.now() - latest.created_at).total_seconds()) + 1
        raise OTPError(f"Please wait {wait}s before requesting another code.",
                       status=429, retry_after=wait)
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OTPChallenge.objects.create(
        phone=phone, code_hash=make_password(code), purpose=purpose,
        expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
        max_attempts=settings.OTP_MAX_ATTEMPTS)
    # Invalidate older unconsumed codes for this phone+purpose.
    OTPChallenge.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True) \
        .exclude(pk=challenge.pk).update(consumed_at=timezone.now())
    send_whatsapp(phone, settings.WHATSAPP_OTP_TEMPLATE,
                  body=f"Your Annalakshmi code is {code}. It expires in "
                       f"{settings.OTP_EXPIRY_MINUTES} minutes.",
                  payload={"code": code}, reference_type="otp", reference_id=challenge.id)
    return challenge, code


def verify_otp(raw_phone, code, purpose="login"):
    phone = normalize_phone(raw_phone)
    challenge = OTPChallenge.objects.filter(
        phone=phone, purpose=purpose, consumed_at__isnull=True).first()
    if challenge is None:
        raise OTPError("No code requested for this number. Request a new code.")
    if challenge.is_expired:
        raise OTPError("That code has expired. Request a new code.")
    if challenge.attempts >= challenge.max_attempts:
        raise OTPError("Too many attempts. Request a new code.", status=429)
    challenge.attempts += 1
    if not check_password(str(code).strip(), challenge.code_hash):
        challenge.save(update_fields=["attempts", "updated_at"])
        remaining = challenge.max_attempts - challenge.attempts
        raise OTPError(f"Incorrect code. {remaining} attempt(s) left.")
    challenge.consumed_at = timezone.now()
    challenge.save(update_fields=["attempts", "consumed_at", "updated_at"])
    user, created = User.objects.get_or_create(phone=phone)
    user.phone_verified_at = timezone.now()
    user.last_login = timezone.now()
    user.save(update_fields=["phone_verified_at", "last_login", "updated_at"])
    # Link a pre-registered family member with this phone, if one exists.
    from apps.families.models import FamilyMember

    member = FamilyMember.objects.filter(phone=phone, user__isnull=True).first()
    if member:
        member.user = user
        member.phone_verified = True
        member.save(update_fields=["user", "phone_verified", "updated_at"])
        if not user.name and member.name:
            user.name = member.name
            user.save(update_fields=["name", "updated_at"])
    token, _ = Token.objects.get_or_create(user=user)
    return user, token, created
