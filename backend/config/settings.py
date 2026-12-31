"""Annalakshmi backend settings.

Every externally-chosen value — deployment host, domain, WhatsApp
account, Facebook/Instagram pages, media storage — is read from the
environment so those choices can be made (and changed) later without
code changes. See docs/configuration.md for the full matrix.

Safe local defaults keep development zero-config. When
APP_ENVIRONMENT=production, startup validation fails loudly if a
required value is missing or still a placeholder.
"""
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


# Release tracks (docs/release-tracks.md):
#   local | alpha (= staging, internal) | beta (opt-in few,
#   invite-only sign-in, separate DB) | production (everyone).
# "alpha" normalizes to the historical "staging" value so every
# staging guard keeps working; beta shares production's fail-loud
# validation below.
APP_ENVIRONMENT = os.environ.get("APP_ENVIRONMENT", "local").lower()
if APP_ENVIRONMENT == "alpha":
    APP_ENVIRONMENT = "staging"
RELEASE_TRACK = {"staging": "alpha", "beta": "beta",
                 "production": "production"}.get(APP_ENVIRONMENT, "local")
# Beta bootstrap allowlist (first organizers); the ongoing list is
# organizer-managed per program in Program settings.
BETA_ALLOWLIST_PHONES = env_list("BETA_ALLOWLIST_PHONES")
# App compatibility / feature flags, served at GET app-config/.
MIN_SUPPORTED_APP_VERSION = os.environ.get(
    "MIN_SUPPORTED_APP_VERSION", "0.1.0")
LATEST_APP_VERSION = os.environ.get("LATEST_APP_VERSION", "0.1.0")
MAINTENANCE_MESSAGE = os.environ.get("MAINTENANCE_MESSAGE", "")
# Native-build force update gate (Dec 28 2026): same app version can
# span several native builds, so gate on build number per platform.
# Kill switch FORCE_UPDATE_ENABLED=false disables the gate entirely.
FORCE_UPDATE_ENABLED = env_bool("FORCE_UPDATE_ENABLED", True)
MIN_ANDROID_VERSION_CODE = int(os.environ.get(
    "MIN_ANDROID_VERSION_CODE", "5"))
MIN_IOS_BUILD_NUMBER = int(os.environ.get("MIN_IOS_BUILD_NUMBER", "9"))
LATEST_ANDROID_VERSION_CODE = int(os.environ.get(
    "LATEST_ANDROID_VERSION_CODE", "5"))
LATEST_IOS_BUILD_NUMBER = int(os.environ.get(
    "LATEST_IOS_BUILD_NUMBER", "9"))
# Grace end date (local day, inclusive): below-minimum builds get a
# daily soft prompt through this date and are hard-blocked after it.
FORCE_UPDATE_AFTER = os.environ.get("FORCE_UPDATE_AFTER", "2027-01-04")
UPDATE_MESSAGE = os.environ.get("UPDATE_MESSAGE", "")
ANDROID_UPDATE_URL = os.environ.get(
    "ANDROID_UPDATE_URL",
    "https://play.google.com/apps/internaltest/4700482823681688892")
IOS_UPDATE_URL = os.environ.get(
    "IOS_UPDATE_URL",
    "itms-beta://beta.itunes.apple.com/v1/app/6852229426")
FEATURE_PROFILE_PICTURE = env_bool("FEATURE_PROFILE_PICTURE", True)
FEATURE_PUSH_NOTIFICATIONS = env_bool("FEATURE_PUSH_NOTIFICATIONS", True)
FEATURE_AUTO_SCHEDULING = env_bool("FEATURE_AUTO_SCHEDULING", True)


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")

# Public URLs are configuration, never code: point these at whatever
# domain is chosen, on whatever host serves it.
# Railway injects RAILWAY_PUBLIC_DOMAIN (e.g. annalakshmi-staging.up.railway.app)
# for services with a generated domain. Use it as the public origin until
# a custom domain is chosen, so signup/action links and CSRF work with
# zero manual domain config. Explicit PUBLIC_BASE_URL always wins.
RAILWAY_PUBLIC_DOMAIN = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()
if RAILWAY_PUBLIC_DOMAIN:
    for _host in (RAILWAY_PUBLIC_DOMAIN, ".up.railway.app"):
        if _host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(_host)
PUBLIC_BASE_URL = os.environ.get(
    "PUBLIC_BASE_URL",
    f"https://{RAILWAY_PUBLIC_DOMAIN}" if RAILWAY_PUBLIC_DOMAIN
    else "http://localhost:8000").rstrip("/")
PUBLIC_SIGNUP_URL = os.environ.get(
    "PUBLIC_SIGNUP_URL", f"{PUBLIC_BASE_URL}/signup")
# Generic invite links (Phase 4): point at the web app origin
# serving /invite/<token> when it differs from the API origin.
PUBLIC_INVITE_URL = os.environ.get(
    "PUBLIC_INVITE_URL", f"{PUBLIC_BASE_URL}/invite")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
if not CSRF_TRUSTED_ORIGINS and PUBLIC_BASE_URL.startswith("https://"):
    CSRF_TRUSTED_ORIGINS = [PUBLIC_BASE_URL]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "drf_spectacular",
    "corsheaders",
    "apps.core",
    "apps.accounts",
    "apps.families",
    "apps.shelters",
    "apps.shifts",
    "apps.communications",
    "apps.recognition",
    "apps.imports",
    "apps.programs",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # Telemetry Phase A: aggregated route/status/duration only.
    "apps.core.telemetry.RequestStatsMiddleware",
]
TELEMETRY_ERROR_RATE_LIMIT_PER_HOUR = int(
    os.environ.get("TELEMETRY_ERROR_RATE_LIMIT_PER_HOUR", "60"))
TELEMETRY_EVENT_RATE_LIMIT_PER_HOUR = int(
    os.environ.get("TELEMETRY_EVENT_RATE_LIMIT_PER_HOUR", "600"))

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
AUTH_USER_MODEL = "accounts.User"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

# --- Database: DATABASE_URL / PG* -> Postgres, otherwise SQLite (local/tests).
_db_url = os.environ.get("DATABASE_URL", "")
if _db_url:
    _u = urlparse(_db_url)
    _sslmode = parse_qs(_u.query).get("sslmode", [""])[0]
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(_u.path.lstrip("/")),
        "USER": unquote(_u.username or ""),
        "PASSWORD": unquote(_u.password or ""),
        "HOST": _u.hostname or "localhost",
        "PORT": str(_u.port or 5432),
        **({"OPTIONS": {"sslmode": _sslmode}} if _sslmode else {}),
    }}
elif os.environ.get("PGDATABASE"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["PGDATABASE"], "USER": os.environ.get("PGUSER", ""),
        "PASSWORD": os.environ.get("PGPASSWORD", ""),
        "HOST": os.environ.get("PGHOST", "localhost"),
        "PORT": os.environ.get("PGPORT", "5432"),
    }}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
    }}

# Cache: REDIS_URL (Railway Redis plugin / compose) -> shared Redis cache
# (rate limits in action links + Meta connect must be shared across
# processes); unset -> per-process local memory (local dev/tests).
REDIS_URL = os.environ.get("REDIS_URL", "")
# Tests must not share a real Redis: rate-limit keys would leak
# across test cases (CI provides REDIS_URL).
if REDIS_URL and "test" not in sys.argv:
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }}
else:
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Los_Angeles"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Media (volunteer photos): local disk for development, any
# S3-compatible bucket (AWS S3, Cloudflare R2, Backblaze B2, MinIO...)
# in staging/production, selected purely by env.
MEDIA_STORAGE_BACKEND = os.environ.get("MEDIA_STORAGE_BACKEND", "local").lower()
# MEDIA_ROOT env lets a Railway volume mount (e.g. /data/media)
# persist photos on staging; production should use S3 (see docs).
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))
AWS_STORAGE_BUCKET_NAME = os.environ.get("AWS_STORAGE_BUCKET_NAME", "")
AWS_S3_REGION_NAME = os.environ.get("AWS_S3_REGION_NAME", "")
AWS_S3_ENDPOINT_URL = os.environ.get("AWS_S3_ENDPOINT_URL", "")
AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY", "")
AWS_S3_CUSTOM_DOMAIN = os.environ.get("AWS_S3_CUSTOM_DOMAIN", "")
if MEDIA_STORAGE_BACKEND == "s3":
    STORAGES = {
        "default": {"BACKEND": "storages.backends.s3.S3Storage"},
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
    }
    MEDIA_URL = (f"https://{AWS_S3_CUSTOM_DOMAIN}/" if AWS_S3_CUSTOM_DOMAIN
                 else f"https://{AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com/")
else:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
    }
    MEDIA_URL = os.environ.get("MEDIA_URL", "/media/")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "/admin/login/"

CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:8081,http://localhost:19006")
if DEBUG:
    CORS_ALLOW_ALL_ORIGINS = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 100,
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Annalakshmi API",
    "DESCRIPTION": "Annalakshmi by Sewa Seattle volunteer scheduling API (v1). "
                   "Sign-in is mobile + WhatsApp OTP only; no passwords.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "ShiftRoleEnum": "apps.shifts.models.ShiftOffer.Role",
        "CoordinatorRoleEnum": "apps.shelters.models.CoordinatorAssignment.Role",
        "MembershipRoleEnum": "apps.programs.models.ProgramMembership.Role",
    },
}

# --- OTP / WhatsApp ---
OTP_EXPIRY_MINUTES = int(os.environ.get("OTP_EXPIRY_MINUTES", "10"))
OTP_MAX_ATTEMPTS = int(os.environ.get("OTP_MAX_ATTEMPTS", "5"))
OTP_RESEND_COOLDOWN_SECONDS = int(os.environ.get("OTP_RESEND_COOLDOWN_SECONDS", "60"))
# OTP abuse throttle by IP/device (issue #4 Phase 0). On unless
# explicitly disabled; limits are per fixed window.
OTP_IP_THROTTLE_ENABLED = os.environ.get(
    "OTP_IP_THROTTLE_ENABLED", "true").lower() in ("1", "true", "yes")
OTP_IP_THROTTLE_WINDOW_SECONDS = int(
    os.environ.get("OTP_IP_THROTTLE_WINDOW_SECONDS", "3600"))
OTP_IP_THROTTLE_LIMIT = int(os.environ.get("OTP_IP_THROTTLE_LIMIT", "300"))
OTP_IP_PHONE_THROTTLE_LIMIT = int(
    os.environ.get("OTP_IP_PHONE_THROTTLE_LIMIT", "10"))
OTP_DEVICE_THROTTLE_LIMIT = int(
    os.environ.get("OTP_DEVICE_THROTTLE_LIMIT", "10"))
# console | cloud (env account) | program (per-program DB config,
# supervisor-editable in-app; env values below are the fallback)
WHATSAPP_PROVIDER = os.environ.get("WHATSAPP_PROVIDER", "console")
WHATSAPP_ACCESS_TOKEN = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_BUSINESS_ACCOUNT_ID = os.environ.get("WHATSAPP_BUSINESS_ACCOUNT_ID", "")
WHATSAPP_WEBHOOK_VERIFY_TOKEN = os.environ.get("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_API_VERSION = os.environ.get("WHATSAPP_API_VERSION", "v21.0")
WHATSAPP_TEMPLATE_LANGUAGE = os.environ.get("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")
# Approved template names in whichever WhatsApp account is chosen.
# Defaults preserve the names the code has always sent.
WHATSAPP_OTP_TEMPLATE = os.environ.get("WHATSAPP_OTP_TEMPLATE", "annalakshmi_otp")
WHATSAPP_OFFER_TEMPLATE = os.environ.get("WHATSAPP_OFFER_TEMPLATE", "sunday_cooking_slot")
# Invite-engine template (name, meals, shelters, date, elapsed
# service phrase; static Open Annalakshmi URL button). Empty until
# Meta approves `signup_invite` as Utility:
# invites then fall back to WHATSAPP_OFFER_TEMPLATE + inbox/push.
# Set WHATSAPP_SIGNUP_INVITE_TEMPLATE=signup_invite once approved.
WHATSAPP_SIGNUP_INVITE_TEMPLATE = os.environ.get(
    "WHATSAPP_SIGNUP_INVITE_TEMPLATE", "")
WHATSAPP_CONFIRMED_TEMPLATE = os.environ.get(
    "WHATSAPP_CONFIRMED_TEMPLATE", "sunday_confirmed")
WHATSAPP_REMINDER_1MONTH_TEMPLATE = os.environ.get(
    "WHATSAPP_REMINDER_1MONTH_TEMPLATE", "reminder_1month")
WHATSAPP_REMINDER_1WEEK_TEMPLATE = os.environ.get(
    "WHATSAPP_REMINDER_1WEEK_TEMPLATE", "reminder_1week")
WHATSAPP_RECOGNITION_TEMPLATE = os.environ.get(
    "WHATSAPP_RECOGNITION_TEMPLATE", "recognition_thank_you")
WHATSAPP_FAMILY_INVITE_TEMPLATE = os.environ.get(
    "WHATSAPP_FAMILY_INVITE_TEMPLATE", "family_invite")
# "X asked to join your family" with Approve/Decline quick replies.
# New template: must be created and approved in Meta before cloud
# sends succeed (docs/whatsapp-templates.md); until then sends log
# as failed and the in-app approve/decline card carries the flow.
WHATSAPP_FAMILY_JOIN_REQUEST_TEMPLATE = os.environ.get(
    "WHATSAPP_FAMILY_JOIN_REQUEST_TEMPLATE", "family_join_request")
# First business message to a non-user volunteer: introduces the
# program, why they are receiving messages, and STOP to opt out.
WHATSAPP_INTRO_TEMPLATE = os.environ.get(
    "WHATSAPP_INTRO_TEMPLATE", "program_intro")
# Waiting-for-pics chase (organizer nudge after the Sunday).
WHATSAPP_SERVICE_COMPLETED_TEMPLATE = os.environ.get(
    "WHATSAPP_SERVICE_COMPLETED_TEMPLATE", "service_completed")
WHATSAPP_REPLACEMENT_TEMPLATE = os.environ.get(
    "WHATSAPP_REPLACEMENT_TEMPLATE", "replacement_needed")
# Config-gated generic templates (docs/whatsapp-templates.md):
# blank until Meta approves each one. Blank = inbox+push only,
# no WhatsApp and no borrowing an unrelated approved template.
# Set e.g. WHATSAPP_SIGNUP_UPDATE_TEMPLATE=signup_update after
# approval (or the per-program template name).
WHATSAPP_SIGNUP_UPDATE_TEMPLATE = os.environ.get(
    "WHATSAPP_SIGNUP_UPDATE_TEMPLATE", "")
WHATSAPP_ORGANIZER_ALERT_TEMPLATE = os.environ.get(
    "WHATSAPP_ORGANIZER_ALERT_TEMPLATE", "")
WHATSAPP_ACCOUNT_UPDATE_TEMPLATE = os.environ.get(
    "WHATSAPP_ACCOUNT_UPDATE_TEMPLATE", "")
WHATSAPP_FAMILY_JOIN_DECISION_TEMPLATE = os.environ.get(
    "WHATSAPP_FAMILY_JOIN_DECISION_TEMPLATE", "")
WHATSAPP_SIGNUP_PICS_NEEDED_TEMPLATE = os.environ.get(
    "WHATSAPP_SIGNUP_PICS_NEEDED_TEMPLATE", "")

# Per-program channel secrets (WhatsApp/FB/IG tokens entered by a
# Program Supervisor in the app) are Fernet-encrypted at rest with
# this key. Generate once per deployment: Fernet.generate_key().
# Unset = dev fallback derived from DJANGO_SECRET_KEY (see
# apps/programs/secrets.py); set it explicitly in production.
PROGRAM_SECRETS_ENCRYPTION_KEY = os.environ.get(
    "PROGRAM_SECRETS_ENCRYPTION_KEY", "")
# Expo push access token (backend only, never EXPO_PUBLIC_*).
# Optional: required only when the Expo project enforces push
# security. When set, push send/receipt calls carry it as a
# Bearer header (apps/communications/app_notifications.py).
EXPO_ACCESS_TOKEN = os.environ.get("EXPO_ACCESS_TOKEN", "")
# Fallback program for legacy shelter-only signup links / old rows.
DEFAULT_PROGRAM_SLUG = os.environ.get("DEFAULT_PROGRAM_SLUG", "sewa-annalakshmi")

# --- Social posting (Facebook Page / Instagram) ---
# Off by default at every level: master switch, per-channel switch, and
# dry-run mode. Live posting requires all three flipped deliberately
# plus the page/account IDs and tokens for whichever pages are chosen.
SOCIAL_POSTING_ENABLED = env_bool("SOCIAL_POSTING_ENABLED", False)
SOCIAL_POSTING_MODE = os.environ.get("SOCIAL_POSTING_MODE", "dry_run").lower()
META_GRAPH_API_VERSION = os.environ.get("META_GRAPH_API_VERSION", "v21.0")
FACEBOOK_POSTING_ENABLED = env_bool("FACEBOOK_POSTING_ENABLED", False)
FACEBOOK_PAGE_ID = os.environ.get("FACEBOOK_PAGE_ID", "")
FACEBOOK_PAGE_ACCESS_TOKEN = os.environ.get("FACEBOOK_PAGE_ACCESS_TOKEN", "")
INSTAGRAM_POSTING_ENABLED = env_bool("INSTAGRAM_POSTING_ENABLED", False)
INSTAGRAM_BUSINESS_ACCOUNT_ID = os.environ.get("INSTAGRAM_BUSINESS_ACCOUNT_ID", "")
INSTAGRAM_ACCESS_TOKEN = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "")

# --- One-tap Meta connect (WhatsApp Embedded Signup / Facebook Login) ---
# A Program Supervisor connects their program's own WhatsApp Business
# account or Facebook Page (+ linked Instagram) from the app instead of
# pasting tokens. This is deployment configuration for the Meta app
# that runs the signup/login flows; the resulting per-program tokens
# are stored encrypted in ProgramChannelConfig (see
# apps/programs/meta_connect.py). Connecting never enables a channel
# or flips posting_mode: going live stays a deliberate supervisor act.
# Connect is enabled per channel only when app id + app secret + that
# channel's config id are all set; otherwise the API returns 503.
META_APP_ID = os.environ.get("META_APP_ID", "")
# Same Meta app as the WhatsApp webhook in most deployments, so the
# secret falls back to WHATSAPP_APP_SECRET when not set separately.
META_APP_SECRET = os.environ.get("META_APP_SECRET", "") or WHATSAPP_APP_SECRET
# Embedded Signup configuration id (WhatsApp) and Facebook Login for
# Business configuration id (Facebook Page / Instagram), from the
# Meta app dashboard. Permissions come from these configurations,
# never from a scope parameter in code.
META_EMBEDDED_SIGNUP_CONFIG_ID = os.environ.get(
    "META_EMBEDDED_SIGNUP_CONFIG_ID", "")
META_FACEBOOK_LOGIN_CONFIG_ID = os.environ.get(
    "META_FACEBOOK_LOGIN_CONFIG_ID", "")
# OAuth redirect target registered in the Meta app; must be https in
# production. Defaults to this deployment's callback endpoint.
META_CONNECT_REDIRECT_URI = os.environ.get(
    "META_CONNECT_REDIRECT_URI",
    f"{PUBLIC_BASE_URL}/api/v1/meta/connect/callback/")
# Deep link the callback redirects to so the app can resume the flow
# (session_id + status only; never codes or tokens).
META_CONNECT_APP_RETURN_URL = os.environ.get(
    "META_CONNECT_APP_RETURN_URL", "annalakshmi://meta-connect")
# Optional 6-digit PIN used to register a newly connected WhatsApp
# phone number (POST /{phone-number-id}/register). Unset = skip
# registration and report it in the setup notes instead of failing.
META_WHATSAPP_REGISTER_PIN = os.environ.get("META_WHATSAPP_REGISTER_PIN", "")

if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Railway healthchecks hit the container over plain HTTP; exempt
    # /healthz/ from the HTTPS redirect or deploys never go healthy.
    SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]


# --- Production configuration validation ---
_PLACEHOLDER_MARKERS = ("example.org", "example.com", "change-me", "dev-only",
                        "ci-only", "localhost", "127.0.0.1")


def _is_placeholder(value):
    return not value or any(m in str(value) for m in _PLACEHOLDER_MARKERS)


def production_config_errors(cfg=None):
    """Return config problems that must block a production boot.

    `cfg` defaults to this module's settings; tests pass explicit dicts.
    Only enforced when APP_ENVIRONMENT is beta or production, so
    local dev and CI
    (console WhatsApp, localhost) keep working with safe defaults.
    """
    if cfg is None:
        cfg = {name: globals().get(name) for name in (
            "SECRET_KEY", "DEBUG", "ALLOWED_HOSTS", "PUBLIC_BASE_URL",
            "PUBLIC_SIGNUP_URL", "WHATSAPP_PROVIDER", "WHATSAPP_ACCESS_TOKEN",
            "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_OTP_TEMPLATE",
            "WHATSAPP_OFFER_TEMPLATE", "WHATSAPP_REMINDER_1MONTH_TEMPLATE",
            "WHATSAPP_REMINDER_1WEEK_TEMPLATE", "MEDIA_STORAGE_BACKEND",
            "AWS_STORAGE_BUCKET_NAME", "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY", "SOCIAL_POSTING_ENABLED",
            "SOCIAL_POSTING_MODE", "FACEBOOK_POSTING_ENABLED",
            "FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN",
            "INSTAGRAM_POSTING_ENABLED", "INSTAGRAM_BUSINESS_ACCOUNT_ID",
            "INSTAGRAM_ACCESS_TOKEN", "META_APP_ID", "META_APP_SECRET",
            "WHATSAPP_APP_SECRET", "META_EMBEDDED_SIGNUP_CONFIG_ID",
            "META_FACEBOOK_LOGIN_CONFIG_ID", "META_CONNECT_REDIRECT_URI",
            "PROGRAM_SECRETS_ENCRYPTION_KEY", "WHATSAPP_WEBHOOK_VERIFY_TOKEN",
            "WHATSAPP_BUSINESS_ACCOUNT_ID", "CORS_ALLOWED_ORIGINS",
            "SECURE_SSL_REDIRECT", "SECURE_HSTS_SECONDS",
            "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE",
            "CSRF_TRUSTED_ORIGINS")}
        cfg["DATABASE_CONFIGURED"] = bool(
            os.environ.get("DATABASE_URL") or os.environ.get("PGDATABASE"))
    errors = []
    if cfg.get("DEBUG"):
        errors.append("DJANGO_DEBUG must be false in production")
    if _is_placeholder(cfg.get("SECRET_KEY")) or len(str(cfg.get("SECRET_KEY"))) < 32:
        errors.append("DJANGO_SECRET_KEY must be a long random secret, not a placeholder")
    base = cfg.get("PUBLIC_BASE_URL") or ""
    if not base.startswith("https://") or _is_placeholder(base):
        errors.append("PUBLIC_BASE_URL must be the real https domain")
    if _is_placeholder(cfg.get("PUBLIC_SIGNUP_URL")):
        errors.append("PUBLIC_SIGNUP_URL must be the real signup URL")
    hosts = cfg.get("ALLOWED_HOSTS") or []
    base_host = urlparse(base).hostname or ""
    if base_host and base_host not in hosts and not any(
            h.startswith(".") and base_host.endswith(h) for h in hosts):
        errors.append("DJANGO_ALLOWED_HOSTS must include the PUBLIC_BASE_URL host")
    if not cfg.get("DATABASE_CONFIGURED", True):
        errors.append("DATABASE_URL (or PGDATABASE) must point at production Postgres")
    if cfg.get("WHATSAPP_PROVIDER") not in ("cloud", "program"):
        errors.append("WHATSAPP_PROVIDER must be 'cloud' (env account) or "
                      "'program' (per-program DB config) in production; "
                      "console sends nothing")
    # Env credentials are required only for the env account; with
    # WHATSAPP_PROVIDER=program each program's supervisor enters its
    # own account in the app (encrypted in DB), env is just fallback.
    if cfg.get("WHATSAPP_PROVIDER") != "program":
        for name in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID"):
            if not cfg.get(name):
                errors.append(f"{name} is required in production")
    for name in ("WHATSAPP_OTP_TEMPLATE", "WHATSAPP_OFFER_TEMPLATE",
                 "WHATSAPP_REMINDER_1MONTH_TEMPLATE",
                 "WHATSAPP_REMINDER_1WEEK_TEMPLATE"):
        if not cfg.get(name):
            errors.append(f"{name} is required in production")
    if cfg.get("MEDIA_STORAGE_BACKEND") != "s3":
        errors.append("MEDIA_STORAGE_BACKEND must be s3 in production "
                      "(local/container media is not durable)")
    for name in ("AWS_STORAGE_BUCKET_NAME", "AWS_ACCESS_KEY_ID",
                 "AWS_SECRET_ACCESS_KEY", "PROGRAM_SECRETS_ENCRYPTION_KEY",
                 "WHATSAPP_WEBHOOK_VERIFY_TOKEN", "WHATSAPP_APP_SECRET",
                 "WHATSAPP_BUSINESS_ACCOUNT_ID"):
        if _is_placeholder(cfg.get(name)) or len(str(cfg.get(name) or "")) < 8:
            errors.append(f"{name} is required in production")
    if "*" in (cfg.get("ALLOWED_HOSTS") or []):
        errors.append("DJANGO_ALLOWED_HOSTS must not contain * in production")
    for flag in ("SECURE_SSL_REDIRECT", "SESSION_COOKIE_SECURE",
                 "CSRF_COOKIE_SECURE"):
        if not cfg.get(flag):
            errors.append(f"{flag} must be enabled in production")
    hsts = cfg.get("SECURE_HSTS_SECONDS")
    if not isinstance(hsts, int) or isinstance(hsts, bool) or hsts <= 0:
        errors.append("SECURE_HSTS_SECONDS must be positive in production")
    for key in ("CORS_ALLOWED_ORIGINS", "CSRF_TRUSTED_ORIGINS"):
        origins = cfg.get(key) or []
        if not origins:
            errors.append(f"{key} must list only production https origins")
            continue
        for origin in origins:
            try:
                parsed = urlparse(str(origin))
                valid = (parsed.scheme == "https" and parsed.hostname
                         and parsed.hostname not in (
                             "localhost", "127.0.0.1", "::1")
                         and not parsed.username and "*" not in str(origin)
                         and not (parsed.path or parsed.params
                                  or parsed.query or parsed.fragment)
                         and parsed.port != 0)
            except ValueError:
                valid = False
            if not valid:
                errors.append(f"{key} must list only production https origins")
                break
    if cfg.get("SOCIAL_POSTING_ENABLED") and cfg.get("SOCIAL_POSTING_MODE") == "live":
        if cfg.get("FACEBOOK_POSTING_ENABLED") and not (
                cfg.get("FACEBOOK_PAGE_ID") and cfg.get("FACEBOOK_PAGE_ACCESS_TOKEN")):
            errors.append("FACEBOOK_PAGE_ID and FACEBOOK_PAGE_ACCESS_TOKEN are "
                          "required for live Facebook posting")
        if cfg.get("INSTAGRAM_POSTING_ENABLED") and not (
                cfg.get("INSTAGRAM_BUSINESS_ACCOUNT_ID")
                and cfg.get("INSTAGRAM_ACCESS_TOKEN")):
            errors.append("INSTAGRAM_BUSINESS_ACCOUNT_ID and INSTAGRAM_ACCESS_TOKEN "
                          "are required for live Instagram posting")
    # One-tap Meta connect is optional, but half-configured is a boot
    # error: once any piece is set, the app secret and an https
    # redirect URI must be there too, or supervisors hit a broken
    # OAuth flow in production instead of a clean "not configured".
    if any(cfg.get(name) for name in (
            "META_APP_ID", "META_EMBEDDED_SIGNUP_CONFIG_ID",
            "META_FACEBOOK_LOGIN_CONFIG_ID")):
        if not (cfg.get("META_APP_SECRET") or cfg.get("WHATSAPP_APP_SECRET")):
            errors.append("META_APP_SECRET (or WHATSAPP_APP_SECRET) is required "
                          "when Meta connect is configured")
        redirect_uri = cfg.get("META_CONNECT_REDIRECT_URI") or (
            f"{base}/api/v1/meta/connect/callback/")
        if not redirect_uri.startswith("https://"):
            errors.append("META_CONNECT_REDIRECT_URI must be an https URL "
                          "when Meta connect is configured")
    return errors


if APP_ENVIRONMENT in ("beta", "production"):
    _errors = production_config_errors()
    if _errors:
        raise ImproperlyConfigured(
            f"{APP_ENVIRONMENT.capitalize()} configuration incomplete:\n- "
            + "\n- ".join(_errors))
