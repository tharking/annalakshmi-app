from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedUUIDModel


class UserManager(BaseUserManager):
    def create_user(self, phone, name="", **extra):
        if not phone:
            raise ValueError("phone is required")
        user = self.model(phone=phone, name=name, **extra)
        user.set_unusable_password()  # volunteers never have passwords; OTP only
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, name="Admin", **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        user = self.create_user(phone, name=name, **extra)
        # Admins may set a password later via createsuperuser flow / shell for
        # Django admin; volunteer OTP logins never use it.
        return user


class User(AbstractBaseUser, PermissionsMixin, TimeStampedUUIDModel):
    """Phone-number identity. Sign-in is mobile + WhatsApp OTP only."""

    phone = models.CharField(max_length=20, unique=True, db_index=True)
    name = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    last_login = models.DateTimeField(null=True, blank=True)

    objects = UserManager()
    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["phone"]

    def __str__(self):
        return self.name or self.phone


class OTPChallenge(TimeStampedUUIDModel):
    """One OTP attempt series for a phone. Codes are stored hashed only."""

    phone = models.CharField(max_length=20, db_index=True)
    code_hash = models.CharField(max_length=255)
    expires_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    consumed_at = models.DateTimeField(null=True, blank=True)
    purpose = models.CharField(max_length=30, default="login")  # login | member_verify

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone", "-created_at"])]

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self):
        return self.consumed_at is None and not self.is_expired and self.attempts < self.max_attempts

    def __str__(self):
        return f"OTP {self.phone} exp {self.expires_at:%Y-%m-%d %H:%M}"
