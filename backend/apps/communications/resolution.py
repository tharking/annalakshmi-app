"""Channel config resolution order (multi-program).

For any send/post, config resolves in this order:
1. The relevant program's ProgramChannelConfig (supervisor-entered
   in the app, secrets encrypted in DB) — when that channel is
   enabled for the program.
2. Deployment environment config (WHATSAPP_* / FACEBOOK_* /
   INSTAGRAM_* env vars) — the pre-program behavior, kept as the
   fallback for the default program and local development.
3. Console/dry-run: nothing real is sent. Only when explicitly
   configured (WHATSAPP_PROVIDER=console) outside beta/production,
   or as the local-dev fallback. Everywhere else an unresolved
   provider is a failed send, never a silent console "success"
   (issue #144): sign-in must not say "Code sent" when nothing
   was sent.

OTP special case: login happens before program context for returning
users. Signup-link joins carry the program slug, so OTP request can
pass program context and use that program's WhatsApp account;
otherwise the env/default account sends the code. Either way the
code itself is program-independent.
"""
from dataclasses import dataclass

from django.conf import settings

TEMPLATE_KINDS = ("otp", "offer", "signup_invite", "confirmed", "reminder_1month",
                  "reminder_1week", "recognition", "family_invite",
                  "family_join_request",
                  "intro", "service_completed", "replacement",
                  "party_join", "signup_update", "organizer_alert",
                  "account_update", "family_join_decision",
                  "signup_pics_needed")
_ENV_TEMPLATE = {
    "otp": "WHATSAPP_OTP_TEMPLATE",
    "offer": "WHATSAPP_OFFER_TEMPLATE",
    "signup_invite": "WHATSAPP_SIGNUP_INVITE_TEMPLATE",
    "confirmed": "WHATSAPP_CONFIRMED_TEMPLATE",
    "reminder_1month": "WHATSAPP_REMINDER_1MONTH_TEMPLATE",
    "reminder_1week": "WHATSAPP_REMINDER_1WEEK_TEMPLATE",
    "recognition": "WHATSAPP_RECOGNITION_TEMPLATE",
    "family_invite": "WHATSAPP_FAMILY_INVITE_TEMPLATE",
    "family_join_request": "WHATSAPP_FAMILY_JOIN_REQUEST_TEMPLATE",
    "intro": "WHATSAPP_INTRO_TEMPLATE",
    "service_completed": "WHATSAPP_SERVICE_COMPLETED_TEMPLATE",
    "replacement": "WHATSAPP_REPLACEMENT_TEMPLATE",
    "party_join": "WHATSAPP_PARTY_JOIN_TEMPLATE",
    "signup_update": "WHATSAPP_SIGNUP_UPDATE_TEMPLATE",
    "organizer_alert": "WHATSAPP_ORGANIZER_ALERT_TEMPLATE",
    "account_update": "WHATSAPP_ACCOUNT_UPDATE_TEMPLATE",
    "family_join_decision": "WHATSAPP_FAMILY_JOIN_DECISION_TEMPLATE",
    "signup_pics_needed": "WHATSAPP_SIGNUP_PICS_NEEDED_TEMPLATE",
}


def channel_config(program):
    if program is None:
        return None
    return getattr(program, "channel_config", None) \
        if hasattr(program, "channel_config") else None


def _config(program):
    if program is None:
        return None
    from apps.programs.models import ProgramChannelConfig

    return ProgramChannelConfig.objects.filter(program=program).first()


@dataclass
class WhatsAppConfig:
    source: str  # program | env | console | unresolved
    access_token: str = ""
    phone_number_id: str = ""
    api_version: str = "v21.0"
    template_language: str = "en_US"
    incomplete_program_config: bool = False


def resolve_whatsapp(program=None):
    cfg = _config(program)
    if cfg is not None and cfg.whatsapp_enabled:
        token = cfg.get_secret("whatsapp_access_token")
        if cfg.whatsapp_phone_number_id and token:
            return WhatsAppConfig(
                source="program", access_token=token,
                phone_number_id=cfg.whatsapp_phone_number_id,
                api_version=cfg.whatsapp_api_version
                or settings.WHATSAPP_API_VERSION,
                template_language=cfg.whatsapp_template_language
                or settings.WHATSAPP_TEMPLATE_LANGUAGE)
        # Enabled but incomplete: do not silently fall back to another
        # program's/env account — surface as a failed send instead.
        return WhatsAppConfig(source="program",
                              incomplete_program_config=True)
    provider = (settings.WHATSAPP_PROVIDER or "").strip().lower()
    environment = (getattr(settings, "APP_ENVIRONMENT", "local")
                   or "local").strip().lower()
    if provider == "cloud" and \
            settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID:
        return WhatsAppConfig(
            source="env", access_token=settings.WHATSAPP_ACCESS_TOKEN,
            phone_number_id=settings.WHATSAPP_PHONE_NUMBER_ID,
            api_version=settings.WHATSAPP_API_VERSION,
            template_language=settings.WHATSAPP_TEMPLATE_LANGUAGE)
    if provider == "cloud":
        return WhatsAppConfig(source="env", incomplete_program_config=True)
    # Console only when explicitly chosen, and never in
    # beta/production (production boot already refuses it; a
    # misconfigured runtime still fails loudly at send time).
    # Staging therefore shows codes only with an explicit
    # WHATSAPP_PROVIDER=console. Local dev keeps the console
    # fallback for an unresolved per-program provider.
    if provider == "console" and environment not in ("beta", "production"):
        return WhatsAppConfig(source="console")
    if environment == "local":
        return WhatsAppConfig(source="console")
    # WHATSAPP_PROVIDER=program with no program context (normal
    # sign-in), a program with WhatsApp not enabled, an unknown
    # provider value, or console in beta/production: unresolved.
    # The env account is not silently substituted under
    # provider=program (it could send from the wrong number);
    # configure the program, use provider=cloud with env
    # credentials, or the send fails and the user is told.
    return WhatsAppConfig(source="unresolved",
                          incomplete_program_config=True)


def resolve_template(program, kind, fallback=""):
    """Template name for a kind: program config, then env, then fallback."""
    if kind:
        cfg = _config(program)
        if cfg is not None:
            name = getattr(cfg, f"whatsapp_{kind}_template", "")
            if name:
                return name
        env_name = _ENV_TEMPLATE.get(kind)
        if env_name and getattr(settings, env_name, ""):
            return getattr(settings, env_name)
    return fallback


@dataclass
class SocialConfig:
    channel: str
    source: str  # program | env | disabled | dry_run
    account_id: str = ""
    token: str = ""
    live: bool = False


def resolve_social(channel, program=None):
    cfg = _config(program)
    if cfg is not None:
        enabled = (cfg.facebook_enabled if channel == "facebook"
                   else cfg.instagram_enabled)
        if enabled:
            if cfg.posting_mode != "live":
                return SocialConfig(channel, "dry_run")
            if channel == "facebook":
                return SocialConfig(
                    channel, "program", account_id=cfg.facebook_page_id,
                    token=cfg.get_secret("facebook_page_access_token"),
                    live=True)
            return SocialConfig(
                channel, "program",
                account_id=cfg.instagram_business_account_id,
                token=cfg.get_secret("instagram_access_token"), live=True)
    # Env fallback (pre-program behavior, triple safety in settings).
    flag = ("FACEBOOK_POSTING_ENABLED" if channel == "facebook"
            else "INSTAGRAM_POSTING_ENABLED")
    if not (settings.SOCIAL_POSTING_ENABLED and getattr(settings, flag, False)):
        return SocialConfig(channel, "disabled")
    if settings.SOCIAL_POSTING_MODE != "live":
        return SocialConfig(channel, "dry_run")
    if channel == "facebook":
        return SocialConfig(channel, "env",
                            account_id=settings.FACEBOOK_PAGE_ID,
                            token=settings.FACEBOOK_PAGE_ACCESS_TOKEN, live=True)
    return SocialConfig(channel, "env",
                        account_id=settings.INSTAGRAM_BUSINESS_ACCOUNT_ID,
                        token=settings.INSTAGRAM_ACCESS_TOKEN, live=True)
