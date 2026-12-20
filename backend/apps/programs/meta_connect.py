"""One-tap Meta connect: WhatsApp Embedded Signup + Facebook Login.

A Program Supervisor connects their program's own WhatsApp Business
account (Embedded Signup) or Facebook Page + linked Instagram
(Facebook Login for Business) from the app, instead of pasting IDs
and tokens into channel settings by hand. The flow:

1. start: mint a MetaConnectSession + signed OAuth state, hand the
   app an authorization URL (browser / in-app web view) and the JS
   SDK config (web) for the same session.
2. callback (public, state-signed) or complete (authenticated, JS
   SDK code): exchange the code server-side, fetch the connectable
   assets (WABAs + phone numbers, or Pages + linked Instagram),
   store them encrypted on the session.
3. select: the supervisor picks one asset (the client auto-selects
   when there is exactly one); IDs + tokens persist into
   ProgramChannelConfig, audit-logged by field name.
4. disconnect: clear the channel's IDs/secrets and disable it, with
   optional best-effort permission revoke at Meta.

Safety invariants:
- Connecting NEVER flips *_enabled or posting_mode. A freshly
  connected channel stays exactly as (in)active as it was; going
  live remains the supervisor's deliberate separate act in channel
  settings (enabled + live mode + credentials, per program).
- Tokens/codes/secrets are never logged, never returned by the API,
  and never put in redirect URLs. Asset payloads are rebuilt field
  by field without token fields; stored assets are Fernet-encrypted
  and wiped on completion/expiry.
- Errors are generic with stable codes; Graph error bodies (which
  can echo request details) are never surfaced to clients.
- Deployment configuration only: app id/secret/config ids come from
  settings (env), per-program results land in ProgramChannelConfig.
  Nothing about a specific Meta app, page, or number is hard-wired.
"""
import hashlib
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.utils import timezone

from .models import (
    ChannelConfigAuditLog,
    MetaConnectSession,
    ProgramChannelConfig,
)
from .secrets import mask_secret

logger = logging.getLogger(__name__)

CHANNELS = ("whatsapp", "facebook")
DISCONNECT_CHANNELS = ("whatsapp", "facebook", "instagram")
SESSION_TTL = timedelta(minutes=30)
_STATE_SALT = "meta-connect-state"

# Generic, user-safe messages per stable error code. Graph failures
# deliberately collapse into meta_graph_error: the underlying body is
# never shown (it can echo tokens/codes back).
ERROR_MESSAGES = {
    "meta_connect_not_configured":
        "Meta connect is not configured for this channel on the server.",
    "invalid_channel": "That channel is not valid for this action.",
    "invalid_state": "This connect link is invalid. Please start again.",
    "session_expired":
        "This connect session has expired. Please start again.",
    "invalid_session_status":
        "This connect session is no longer waiting for authorization.",
    "authorization_denied":
        "Authorization was cancelled or denied at Meta.",
    "missing_code": "Meta did not return an authorization code.",
    "code_exchange_failed":
        "Could not exchange the authorization code with Meta. "
        "Please try connecting again.",
    "meta_graph_error":
        "Meta returned an error. Please try connecting again.",
    "no_whatsapp_assets":
        "No WhatsApp Business account with a phone number was found "
        "for this login.",
    "no_facebook_pages":
        "No Facebook Pages were found for this login.",
    "invalid_selection":
        "That selection is not one of the connected assets.",
    "rate_limited": "Too many connect attempts. Please wait a minute.",
}


class MetaConnectError(Exception):
    """Connect failure with a stable code and generic message."""

    def __init__(self, code, http_status=400):
        self.code = code
        self.http_status = http_status
        self.message = ERROR_MESSAGES.get(
            code, "Meta connect failed. Please try again.")
        super().__init__(self.code)


# --- Deployment configuration -------------------------------------------

def app_id():
    return getattr(settings, "META_APP_ID", "") or ""


def app_secret():
    # META_APP_SECRET defaults to WHATSAPP_APP_SECRET in settings, but
    # resolve the fallback here too so overrides of either take effect.
    return (getattr(settings, "META_APP_SECRET", "")
            or getattr(settings, "WHATSAPP_APP_SECRET", "") or "")


def config_id_for_channel(channel):
    if channel == "whatsapp":
        return getattr(settings, "META_EMBEDDED_SIGNUP_CONFIG_ID", "") or ""
    if channel == "facebook":
        return getattr(settings, "META_FACEBOOK_LOGIN_CONFIG_ID", "") or ""
    return ""


def redirect_uri():
    return (getattr(settings, "META_CONNECT_REDIRECT_URI", "")
            or f"{settings.PUBLIC_BASE_URL.rstrip('/')}"
               "/api/v1/meta/connect/callback/")


def app_return_url():
    return (getattr(settings, "META_CONNECT_APP_RETURN_URL", "")
            or "annalakshmi://meta-connect")


def graph_version():
    return (getattr(settings, "META_GRAPH_API_VERSION", "")
            or getattr(settings, "WHATSAPP_API_VERSION", "") or "v21.0")


def is_configured(channel):
    """Connect is enabled only with app id + secret + config id."""
    return bool(app_id() and app_secret()
                and config_id_for_channel(channel))


def configured_channels():
    return {channel: is_configured(channel) for channel in CHANNELS}


def sdk_extras(channel):
    # Embedded Signup requires sessionInfoVersion 3 so the JS SDK
    # returns the session info (WABA/phone ids) alongside the code.
    return {"sessionInfoVersion": 3} if channel == "whatsapp" else {}


def sdk_config(channel):
    return {"app_id": app_id(),
            "config_id": config_id_for_channel(channel),
            "extras": sdk_extras(channel)}


# --- Sessions and signed state ------------------------------------------

def create_session(program, user, channel):
    if channel not in CHANNELS:
        raise MetaConnectError("invalid_channel")
    if not is_configured(channel):
        raise MetaConnectError("meta_connect_not_configured", http_status=503)
    return MetaConnectSession.objects.create(
        program=program, user=user, channel=channel,
        state_nonce=secrets.token_urlsafe(32),
        expires_at=timezone.now() + SESSION_TTL)


def sign_state(session):
    """Signed, expiring OAuth state bound to this exact session."""
    return signing.dumps({
        "session_id": str(session.id),
        "user_id": str(session.user_id),
        "program_id": str(session.program_id),
        "channel": session.channel,
        "nonce": session.state_nonce,
    }, salt=_STATE_SALT)


def verify_state(state):
    """Resolve a signed state to its session or raise MetaConnectError.

    Every binding (session, user, program, channel, nonce) must match
    the stored row; signature expiry and session expiry both surface
    as session_expired, everything else as invalid_state.
    """
    if not state:
        raise MetaConnectError("invalid_state")
    try:
        payload = signing.loads(
            state, salt=_STATE_SALT,
            max_age=int(SESSION_TTL.total_seconds()))
    except signing.SignatureExpired:
        raise MetaConnectError("session_expired") from None
    except signing.BadSignature:
        raise MetaConnectError("invalid_state") from None
    if not isinstance(payload, dict):
        raise MetaConnectError("invalid_state")
    session = (MetaConnectSession.objects
               .select_related("program", "user")
               .filter(pk=payload.get("session_id")).first())
    if (session is None
            or str(session.user_id) != str(payload.get("user_id"))
            or str(session.program_id) != str(payload.get("program_id"))
            or session.channel != payload.get("channel")
            or not secrets.compare_digest(
                session.state_nonce, str(payload.get("nonce") or ""))):
        raise MetaConnectError("invalid_state")
    return session


def authorization_url(session):
    """Meta OAuth dialog URL for the browser / web-view flow.

    Permissions come from the login configuration (config_id), so no
    scope parameter is sent. override_default_response_type makes the
    dialog return a code (exchanged server-side) instead of a token.
    """
    params = {
        "client_id": app_id(),
        "config_id": config_id_for_channel(session.channel),
        "response_type": "code",
        "override_default_response_type": "true",
        "redirect_uri": redirect_uri(),
        "state": sign_state(session),
    }
    extras = sdk_extras(session.channel)
    if extras:
        params["extras"] = json.dumps(extras, separators=(",", ":"))
    query = urllib.parse.urlencode(params)
    return (f"https://www.facebook.com/{graph_version()}/dialog/oauth"
            f"?{query}")


def expire_if_needed(session):
    """Mark a live session expired (wiping stored tokens) past its TTL."""
    if session.status in (MetaConnectSession.Status.PENDING_AUTH,
                          MetaConnectSession.Status.ASSETS_PENDING) \
            and session.is_expired:
        session.status = MetaConnectSession.Status.EXPIRED
        session.error_code = "session_expired"
        session.assets_enc = ""
        session.save(update_fields=[
            "status", "error_code", "assets_enc", "updated_at"])
        return True
    return False


def fail_session(session, code):
    session.status = MetaConnectSession.Status.FAILED
    session.error_code = code
    session.assets_enc = ""
    session.save(update_fields=[
        "status", "error_code", "assets_enc", "updated_at"])


# --- Graph client (urllib, like communications/social.py; mocked in
# tests at these functions). Params may contain secrets: never log
# them, and never surface Graph error bodies to clients. -------------

def _graph_request(method, path, params=None, token=None, json_body=False):
    url = f"https://graph.facebook.com/{graph_version()}/{path.lstrip('/')}"
    params = dict(params or {})
    data = None
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if method == "GET":
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
    elif json_body:
        data = json.dumps(params).encode()
        headers["Content-Type"] = "application/json"
    elif params:
        data = urllib.parse.urlencode(params).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(
        url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:  # noqa: S310 (fixed Meta host)
            payload = json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        # Status only: the body can echo request details (incl. codes).
        logger.warning("Meta Graph %s %s failed: HTTP %s",
                       method, path, exc.code)
        raise MetaConnectError("meta_graph_error", http_status=502) from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        logger.warning("Meta Graph %s %s failed: %s",
                       method, path, type(exc).__name__)
        raise MetaConnectError("meta_graph_error", http_status=502) from None
    if isinstance(payload, dict) and payload.get("error"):
        logger.warning("Meta Graph %s %s returned an error", method, path)
        raise MetaConnectError("meta_graph_error", http_status=502)
    return payload if isinstance(payload, dict) else {}


def _graph_get(path, params=None, token=None):
    return _graph_request("GET", path, params=params, token=token)


def _graph_post(path, params=None, token=None, json_body=False):
    return _graph_request("POST", path, params=params, token=token,
                          json_body=json_body)


def _graph_delete(path, params=None, token=None):
    return _graph_request("DELETE", path, params=params, token=token)


# --- Code exchange and asset fetching -----------------------------------

def exchange_code(channel, code):
    """Exchange an OAuth code for a user/system-user access token.

    Embedded Signup codes are exchanged WITHOUT redirect_uri (the JS
    SDK / dialog flow for WhatsApp does not bind one); Facebook Login
    codes must repeat the redirect_uri used in the dialog. Facebook
    then upgrades to a long-lived user token so the Page tokens
    derived from it do not expire with the short-lived login token.
    """
    params = {"client_id": app_id(), "client_secret": app_secret(),
              "code": code}
    if channel == "facebook":
        params["redirect_uri"] = redirect_uri()
    try:
        result = _graph_get("oauth/access_token", params)
    except MetaConnectError:
        raise MetaConnectError(
            "code_exchange_failed", http_status=502) from None
    token = result.get("access_token") or ""
    if not token:
        raise MetaConnectError("code_exchange_failed", http_status=502)
    if channel == "facebook":
        try:
            upgraded = _graph_get("oauth/access_token", {
                "grant_type": "fb_exchange_token",
                "client_id": app_id(),
                "client_secret": app_secret(),
                "fb_exchange_token": token,
            })
        except MetaConnectError:
            raise MetaConnectError(
                "code_exchange_failed", http_status=502) from None
        token = upgraded.get("access_token") or ""
        if not token:
            raise MetaConnectError("code_exchange_failed", http_status=502)
    return token


def fetch_whatsapp_assets(access_token):
    """WABAs granted to this token (via debug_token granular scopes),
    each with its phone numbers. Internal shape includes the token;
    session_payload strips it before anything reaches a client."""
    debug = _graph_get("debug_token", {
        "input_token": access_token,
        "access_token": f"{app_id()}|{app_secret()}",
    })
    data = debug.get("data") or {}
    waba_ids = []
    for scope in data.get("granular_scopes") or []:
        if scope.get("scope") == "whatsapp_business_management":
            for target_id in scope.get("target_ids") or []:
                if str(target_id) not in waba_ids:
                    waba_ids.append(str(target_id))
    accounts = []
    for waba_id in waba_ids:
        info = _graph_get(waba_id, {"fields": "name"}, token=access_token)
        phones = _graph_get(
            f"{waba_id}/phone_numbers",
            {"fields": "id,display_phone_number,verified_name,status"},
            token=access_token)
        accounts.append({
            "waba_id": waba_id,
            "name": info.get("name") or "",
            "phone_numbers": [{
                "id": str(phone.get("id") or ""),
                "display_number": phone.get("display_phone_number") or "",
                "verified_name": phone.get("verified_name") or "",
                "status": phone.get("status") or "",
            } for phone in phones.get("data") or [] if phone.get("id")],
        })
    if not any(account["phone_numbers"] for account in accounts):
        raise MetaConnectError("no_whatsapp_assets")
    return {"access_token": access_token, "whatsapp_accounts": accounts}


def fetch_facebook_assets(access_token):
    """Pages this login manages, each with its Page token and linked
    Instagram business account (if any). Internal shape only."""
    result = _graph_get("me/accounts", {
        "fields": "id,name,username,access_token,"
                  "instagram_business_account{id,username}",
    }, token=access_token)
    pages = []
    for page in result.get("data") or []:
        if not page.get("id") or not page.get("access_token"):
            continue
        instagram = page.get("instagram_business_account") or {}
        pages.append({
            "page_id": str(page["id"]),
            "name": page.get("name") or "",
            "handle": page.get("username") or "",
            "access_token": page["access_token"],
            "instagram": ({
                "id": str(instagram["id"]),
                "username": instagram.get("username") or "",
            } if instagram.get("id") else None),
        })
    if not pages:
        raise MetaConnectError("no_facebook_pages")
    return {"access_token": access_token, "pages": pages}


def complete_session(session, code):
    """Exchange the code and store fetched assets (encrypted).

    The code is single-use, so any failure fails the session; the
    supervisor simply starts a fresh connect.
    """
    if expire_if_needed(session):
        raise MetaConnectError("session_expired", http_status=410)
    if session.status != MetaConnectSession.Status.PENDING_AUTH:
        raise MetaConnectError("invalid_session_status", http_status=409)
    if not code:
        fail_session(session, "missing_code")
        raise MetaConnectError("missing_code")
    try:
        access_token = exchange_code(session.channel, code)
        if session.channel == "whatsapp":
            assets = fetch_whatsapp_assets(access_token)
        else:
            assets = fetch_facebook_assets(access_token)
    except MetaConnectError as exc:
        fail_session(session, exc.code)
        raise
    except Exception:  # never leak internals; session is failed cleanly
        logger.exception("Meta connect completion failed unexpectedly")
        fail_session(session, "meta_graph_error")
        raise MetaConnectError(
            "meta_graph_error", http_status=502) from None
    session.set_assets(assets)
    session.status = MetaConnectSession.Status.ASSETS_PENDING
    session.error_code = ""
    session.save(update_fields=[
        "assets_enc", "status", "error_code", "updated_at"])
    return session


def session_payload(session):
    """Client-safe session view: assets rebuilt without any tokens."""
    expire_if_needed(session)
    assets = (session.get_assets()
              if session.status == MetaConnectSession.Status.ASSETS_PENDING
              else {})
    error = None
    if session.error_code:
        message = ERROR_MESSAGES.get(
            session.error_code, "Meta connect failed. Please try again.")
        error = {"code": session.error_code,
                 "detail": message, "message": message}
    return {
        "session_id": str(session.id),
        "channel": session.channel,
        "status": session.status,
        "assets": {
            "whatsapp_accounts": [{
                "waba_id": account.get("waba_id", ""),
                "name": account.get("name", ""),
                "phone_numbers": [{
                    "id": phone.get("id", ""),
                    "display_number": phone.get("display_number", ""),
                    "verified_name": phone.get("verified_name", ""),
                    "status": phone.get("status", ""),
                } for phone in account.get("phone_numbers") or []],
            } for account in assets.get("whatsapp_accounts") or []],
            "pages": [{
                "page_id": page.get("page_id", ""),
                "name": page.get("name", ""),
                "handle": page.get("handle", ""),
                "instagram": ({"id": page["instagram"].get("id", ""),
                               "username":
                                   page["instagram"].get("username", "")}
                              if page.get("instagram") else None),
            } for page in assets.get("pages") or []],
        },
        "error": error,
        "error_code": session.error_code,
        "expires_at": session.expires_at.isoformat(),
    }


# --- Persisting a selection ----------------------------------------------

def _channel_config(program):
    config, _ = ProgramChannelConfig.objects.get_or_create(program=program)
    return config


def _audit(program, user, changed_fields):
    ChannelConfigAuditLog.objects.create(
        program=program, changed_by=user,
        changed_fields=sorted(set(changed_fields)))


def _require_selectable(session):
    if expire_if_needed(session):
        raise MetaConnectError("session_expired", http_status=410)
    if session.status != MetaConnectSession.Status.ASSETS_PENDING:
        raise MetaConnectError("invalid_session_status", http_status=409)


def _mark_completed(session):
    session.status = MetaConnectSession.Status.COMPLETED
    session.error_code = ""
    session.assets_enc = ""  # tokens now live only in channel config
    session.completed_at = timezone.now()
    session.save(update_fields=[
        "status", "error_code", "assets_enc", "completed_at", "updated_at"])


def select_whatsapp(session, waba_id, phone_number_id, user):
    """Persist the chosen WABA + phone number; run webhook subscribe
    and (when a PIN is configured) phone registration. Setup failures
    are reported in notes, never fatal: the connection itself is
    saved and the supervisor can finish setup in Meta's dashboard.
    *_enabled and posting_mode are deliberately untouched."""
    _require_selectable(session)
    assets = session.get_assets()
    account = next((a for a in assets.get("whatsapp_accounts") or []
                    if a.get("waba_id") == str(waba_id)), None)
    phone = next((p for p in (account or {}).get("phone_numbers") or []
                  if p.get("id") == str(phone_number_id)), None)
    access_token = assets.get("access_token") or ""
    if account is None or phone is None or not access_token:
        raise MetaConnectError("invalid_selection")

    config = _channel_config(session.program)
    config.whatsapp_business_account_id = account["waba_id"]
    config.whatsapp_phone_number_id = phone["id"]
    config.whatsapp_display_number = phone.get("display_number") or ""
    config.set_secret("whatsapp_access_token", access_token)
    config.last_updated_by = user
    config.save(update_fields=[
        "whatsapp_business_account_id", "whatsapp_phone_number_id",
        "whatsapp_display_number", "whatsapp_access_token_enc",
        "last_updated_by", "updated_at"])
    _audit(session.program, user, [
        "whatsapp_business_account_id", "whatsapp_phone_number_id",
        "whatsapp_display_number", "whatsapp_access_token"])

    setup = {"webhook_subscribed": False, "phone_registered": False,
             "notes": []}
    try:
        result = _graph_post(
            f"{account['waba_id']}/subscribed_apps", {}, token=access_token)
        if result.get("success") is False:
            raise MetaConnectError("meta_graph_error", http_status=502)
        setup["webhook_subscribed"] = True
    except Exception:
        setup["notes"].append(
            "Webhook subscription could not be completed automatically. "
            "Subscribe this app to the WhatsApp account in Meta's "
            "dashboard so incoming messages are received.")
    pin = getattr(settings, "META_WHATSAPP_REGISTER_PIN", "") or ""
    if not pin:
        setup["notes"].append(
            "Phone number registration was skipped because no "
            "registration PIN is configured on the server "
            "(META_WHATSAPP_REGISTER_PIN). Register the number in "
            "Meta's dashboard if it is not already registered.")
    else:
        try:
            _graph_post(f"{phone['id']}/register",
                        {"messaging_product": "whatsapp", "pin": pin},
                        token=access_token, json_body=True)
            setup["phone_registered"] = True
        except Exception:
            setup["notes"].append(
                "Phone number registration could not be completed "
                "automatically. Register the number in Meta's "
                "dashboard (it may already be registered).")
    _mark_completed(session)
    return config, setup


def select_facebook(session, page_id, connect_instagram, user):
    """Persist the chosen Page (and its linked Instagram, when chosen).
    The Page token doubles as the Instagram token, as the Instagram
    Graph API expects. *_enabled and posting_mode are untouched, and
    an existing Instagram connection is left alone when the supervisor
    does not choose to connect Instagram this time."""
    _require_selectable(session)
    assets = session.get_assets()
    page = next((p for p in assets.get("pages") or []
                 if p.get("page_id") == str(page_id)), None)
    if page is None or not page.get("access_token"):
        raise MetaConnectError("invalid_selection")

    config = _channel_config(session.program)
    config.facebook_page_id = page["page_id"]
    config.facebook_handle = page.get("handle") or ""
    config.set_secret("facebook_page_access_token", page["access_token"])
    changed = ["facebook_page_id", "facebook_handle",
               "facebook_page_access_token"]
    update_fields = ["facebook_page_id", "facebook_handle",
                     "facebook_page_access_token_enc"]
    setup = {"webhook_subscribed": False, "phone_registered": False,
             "instagram_connected": False, "notes": []}
    instagram = page.get("instagram")
    if connect_instagram and instagram:
        config.instagram_business_account_id = instagram["id"]
        config.instagram_handle = instagram.get("username") or ""
        config.set_secret("instagram_access_token", page["access_token"])
        changed += ["instagram_business_account_id", "instagram_handle",
                    "instagram_access_token"]
        update_fields += ["instagram_business_account_id",
                          "instagram_handle", "instagram_access_token_enc"]
        setup["instagram_connected"] = True
    elif connect_instagram:
        setup["notes"].append(
            "No Instagram business account is linked to this Facebook "
            "Page, so Instagram was not connected.")
    config.last_updated_by = user
    config.save(update_fields=[*update_fields, "last_updated_by",
                               "updated_at"])
    _audit(session.program, user, changed)
    _mark_completed(session)
    return config, setup


# --- Disconnect ------------------------------------------------------------

# channel -> (enabled field, plain fields to clear, secret field)
_DISCONNECT_FIELDS = {
    "whatsapp": ("whatsapp_enabled",
                 ["whatsapp_phone_number_id",
                  "whatsapp_business_account_id",
                  "whatsapp_display_number"],
                 "whatsapp_access_token"),
    "facebook": ("facebook_enabled",
                 ["facebook_page_id", "facebook_handle"],
                 "facebook_page_access_token"),
    "instagram": ("instagram_enabled",
                  ["instagram_business_account_id", "instagram_handle"],
                  "instagram_access_token"),
}


def disconnect_channel(program, channel, user, revoke=False):
    """Clear a channel's connection and disable it.

    Only that channel is touched (disconnecting Facebook leaves a
    connected Instagram in place, and vice versa); posting_mode is
    left as the supervisor set it. Revoke is best-effort: local
    clearing happens regardless of Meta's answer.
    """
    if channel not in _DISCONNECT_FIELDS:
        raise MetaConnectError("invalid_channel")
    enabled_field, plain_fields, secret_field = _DISCONNECT_FIELDS[channel]
    config = _channel_config(program)
    if revoke:
        token = config.get_secret(secret_field)
        if token:
            try:
                _graph_delete("me/permissions", token=token)
            except Exception:
                logger.warning(
                    "Meta permission revoke failed for channel %s", channel)
    setattr(config, enabled_field, False)
    for field in plain_fields:
        setattr(config, field, "")
    config.set_secret(secret_field, "")
    config.last_updated_by = user
    config.save(update_fields=[
        enabled_field, *plain_fields, f"{secret_field}_enc",
        "last_updated_by", "updated_at"])
    _audit(program, user, [enabled_field, *plain_fields, secret_field])
    return config


# --- Status / health --------------------------------------------------------

def token_health(token):
    """debug_token summary: validity, expiry, scopes. Never the token."""
    if not token:
        return {"checked": True, "valid": False,
                "expires_at": None, "scopes": []}
    try:
        debug = _graph_get("debug_token", {
            "input_token": token,
            "access_token": f"{app_id()}|{app_secret()}",
        })
    except Exception:
        return {"checked": True, "valid": False,
                "expires_at": None, "scopes": [],
                "error_code": "health_check_failed"}
    data = debug.get("data") or {}
    expires_at = data.get("expires_at") or 0
    return {
        "checked": True,
        "valid": bool(data.get("is_valid")),
        # 0 means the token does not expire.
        "expires_at": (datetime.fromtimestamp(expires_at, tz=UTC).isoformat()
                       if expires_at else None),
        "scopes": list(data.get("scopes") or []),
    }


def status_payload(program, health=False):
    """Masked connection status per channel for the supervisor UI."""
    config = _channel_config(program)

    def channel_health(secret_field):
        if not health:
            return None
        return token_health(config.get_secret(secret_field))

    whatsapp_token = config.secret_configured("whatsapp_access_token")
    facebook_token = config.secret_configured("facebook_page_access_token")
    instagram_token = config.secret_configured("instagram_access_token")
    return {
        "configured": configured_channels(),
        "posting_mode": config.posting_mode,
        "whatsapp": {
            "connected": bool(config.whatsapp_phone_number_id
                              and config.whatsapp_business_account_id
                              and whatsapp_token),
            "enabled": config.whatsapp_enabled,
            "display_number": config.whatsapp_display_number,
            "phone_number_id_masked":
                mask_secret(config.whatsapp_phone_number_id),
            "business_account_id_masked":
                mask_secret(config.whatsapp_business_account_id),
            "token_configured": whatsapp_token,
            "health": channel_health("whatsapp_access_token"),
        },
        "facebook": {
            "connected": bool(config.facebook_page_id and facebook_token),
            "enabled": config.facebook_enabled,
            "page_id_masked": mask_secret(config.facebook_page_id),
            "handle": config.facebook_handle,
            "token_configured": facebook_token,
            "health": channel_health("facebook_page_access_token"),
        },
        "instagram": {
            "connected": bool(config.instagram_business_account_id
                              and instagram_token),
            "enabled": config.instagram_enabled,
            "account_id_masked":
                mask_secret(config.instagram_business_account_id),
            "handle": config.instagram_handle,
            "token_configured": instagram_token,
            "health": channel_health("instagram_access_token"),
        },
    }


# --- Rate limiting (cache fixed window, like shifts/action_links.py) -----

def rate_limited(request, bucket, identifier="", limit=10, window=60):
    """True when this bucket+identifier+IP exceeds `limit` per window."""
    ip = request.META.get("REMOTE_ADDR", "")
    digest = hashlib.sha256(f"{identifier}:{ip}".encode()).hexdigest()
    key = f"meta-connect:{bucket}:{digest[:24]}"
    try:
        count = cache.incr(key)
    except ValueError:
        if cache.add(key, 1, timeout=window):
            count = 1
        else:
            try:
                count = cache.incr(key)
            except ValueError:
                count = 1
    return count > limit
