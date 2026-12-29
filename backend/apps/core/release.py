"""Release tracks: alpha (staging) -> beta (opt-in few) ->
production (everyone). See docs/release-tracks.md.

APP_ENVIRONMENT values: local | alpha/staging | beta | production.
Alpha is the existing staging environment (real data, internal);
beta is a separate environment/database with invite-only sign-in;
production is open. Beta and production share production-grade
boot validation and never get demo/test shortcuts.
"""
from django.conf import settings

from .utils import is_listed_test_phone, normalize_phone

BETA_DETAIL = (
    "Annalakshmi is in a small beta right now, and this number is "
    "not on the beta list yet. Please ask an organizer to add you, "
    "then sign in again.")
BETA_CODE = "beta_not_invited"


def release_track():
    env = (getattr(settings, "APP_ENVIRONMENT", "") or "local").lower()
    if env in ("alpha", "staging"):
        return "alpha"
    if env in ("beta", "production"):
        return env
    return "local"


def is_beta():
    return release_track() == "beta"


def is_production_like():
    """Beta + production: no demo data, no simulation, no pattern
    test numbers, production-grade config required."""
    return release_track() in ("beta", "production")


def beta_allowlisted(phone, program=None):
    """True when this number may sign in on the beta track:
    env bootstrap list, program allowlist (organizer-managed in
    Program settings), organizer/staff account, or an explicitly
    listed test number. Blocked numbers still cannot sign up to
    serve; that rule is enforced separately, as everywhere."""
    normalized = normalize_phone(phone)
    if not normalized:
        return False
    env_list = [normalize_phone(n) for n in
                getattr(settings, "BETA_ALLOWLIST_PHONES", [])]
    if normalized in env_list:
        return True
    if is_listed_test_phone(normalized, program):
        return True
    from apps.programs.models import Program, ProgramSupervisor

    programs = ([program] if program is not None
                else list(Program.objects.filter(is_active=True)))
    for prog in programs:
        if normalized in [normalize_phone(n) for n in
                          (prog.beta_allowlist_phone_numbers or [])]:
            return True
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.filter(phone=normalized).first()
    if user is None:
        return False
    if user.is_staff or user.is_superuser:
        return True
    return ProgramSupervisor.objects.filter(
        user=user, is_active=True).exists()


def beta_gate_error(phone, program=None):
    """(detail, code) when beta sign-in must refuse, else None.
    Checked before any OTP is sent, so a non-beta number never
    receives a WhatsApp code from the beta environment."""
    if not is_beta():
        return None
    if beta_allowlisted(phone, program):
        return None
    return BETA_DETAIL, BETA_CODE


def app_config_payload():
    """Public, no-auth: track, version compatibility, feature
    flags. The app checks this on launch; an old native build
    below min_supported is told to update (OTA cannot fix a
    native/runtime mismatch)."""
    return {
        "release_track": release_track(),
        "environment": getattr(settings, "APP_ENVIRONMENT", "local"),
        "beta_invite_only": is_beta(),
        "min_supported_app_version": getattr(
            settings, "MIN_SUPPORTED_APP_VERSION", "0.1.0"),
        "latest_app_version": getattr(
            settings, "LATEST_APP_VERSION", "0.1.0"),
        "maintenance_message": getattr(
            settings, "MAINTENANCE_MESSAGE", ""),
        "force_update_enabled": getattr(
            settings, "FORCE_UPDATE_ENABLED", True),
        "min_android_version_code": getattr(
            settings, "MIN_ANDROID_VERSION_CODE", 5),
        "min_ios_build_number": getattr(
            settings, "MIN_IOS_BUILD_NUMBER", 9),
        "latest_android_version_code": getattr(
            settings, "LATEST_ANDROID_VERSION_CODE", 5),
        "latest_ios_build_number": getattr(
            settings, "LATEST_IOS_BUILD_NUMBER", 9),
        "force_update_after": getattr(
            settings, "FORCE_UPDATE_AFTER", "2027-01-04"),
        "update_message": getattr(settings, "UPDATE_MESSAGE", ""),
        "android_update_url": getattr(
            settings, "ANDROID_UPDATE_URL",
            "https://play.google.com/apps/internaltest/4700482823681688892"),
        "ios_update_url": getattr(
            settings, "IOS_UPDATE_URL",
            "itms-beta://beta.itunes.apple.com/v1/app/6852229426"),
        "feature_flags": {
            "profile_picture": getattr(
                settings, "FEATURE_PROFILE_PICTURE", True),
            "push_notifications": getattr(
                settings, "FEATURE_PUSH_NOTIFICATIONS", True),
            "auto_scheduling": getattr(
                settings, "FEATURE_AUTO_SCHEDULING", True),
        },
    }
