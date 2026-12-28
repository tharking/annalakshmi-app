"""WhatsApp provider interface.

Dev/console provider (default): logs the message and records a
NotificationLog with status=dev. No real message is sent.

WhatsApp Cloud API provider (WHATSAPP_PROVIDER=cloud + token + phone-number-id
env vars): posts a template message to graph.facebook.com. This is a working
sender for the 10 approved templates (docs/whatsapp-templates.md).
Callers pass payload={"template_params": [...], "button_payloads": [...]}
(or {"code": ...} for OTP); components are built centrally here so
variable order / button indices live in one place.
"""
import contextvars
import json
import logging
import urllib.request
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# While set, every send is forced to the console provider (logged,
# status=dev, nothing real leaves). Staging simulation links wrap
# their domain action in this so a simulated reply can never trigger
# a real WhatsApp confirmation/welcome/OTP to a volunteer, even if a
# live provider is later configured on staging.
_force_console = contextvars.ContextVar(
    "whatsapp_force_console", default=False)


@contextmanager
def force_console_whatsapp():
    token = _force_console.set(True)
    try:
        yield
    finally:
        _force_console.reset(token)


# Approved-template contract: kind -> (body variable count, button count).
# Button labels/order are baked into the Meta template; we only send
# the payload echoed back on tap. OTP's copy-code button takes the
# code itself as a text parameter.
TEMPLATE_SPECS = {
    "otp": (1, 1),
    "intro": (1, 3),
    "offer": (3, 2),
    "confirmed": (3, 0),
    "reminder_1month": (3, 2),
    "reminder_1week": (3, 2),
    "replacement": (3, 2),
    "family_invite": (2, 2),
    # Approved Dec 26, 2026: approver first name, requester name;
    # buttons Approve / Decline.
    "family_join_request": (2, 2),
    "party_join": (4, 0),
    "service_completed": (3, 0),
}


def first_name(name, fallback="friend"):
    """Safe first name for a template variable (never a phone)."""
    from apps.core.utils import display_name

    cleaned = display_name(name or "", fallback="")
    return cleaned.split()[0] if cleaned.split() else fallback


def button_payload(kind, action, reference_id=""):
    return f"annalakshmi:v1:{kind}:{action}:{reference_id or ''}"


def build_template_components(template_kind, payload):
    """Meta components for a kind; raises ValueError on bad arity."""
    payload = payload or {}
    params = [str(v) for v in (payload.get("template_params") or [])]
    if template_kind == "otp" and payload.get("code"):
        params = [str(payload["code"])]
    buttons = [str(v) for v in (payload.get("button_payloads") or [])]
    spec = TEMPLATE_SPECS.get(template_kind or "")
    if spec is not None:
        want_params, want_buttons = spec
        if len(params) != want_params or any(not v.strip() for v in params):
            raise ValueError(
                f"template {template_kind} needs {want_params} non-empty "
                f"body variables, got {params!r}")
        if template_kind != "otp" and buttons and len(buttons) != want_buttons:
            raise ValueError(
                f"template {template_kind} needs {want_buttons} button "
                f"payloads, got {len(buttons)}")
    components = []
    if params:
        components.append({"type": "body", "parameters": [
            {"type": "text", "text": v} for v in params]})
    if template_kind == "otp":
        components.append({
            "type": "button", "sub_type": "url", "index": "0",
            "parameters": [{"type": "text", "text": params[0]}]})
    else:
        for index, value in enumerate(buttons):
            components.append({
                "type": "button", "sub_type": "quick_reply",
                "index": str(index),
                "parameters": [{"type": "payload", "payload": value}]})
    return components


class ConsoleProvider:
    name = "console"

    def send(self, phone, template, body="", payload=None, user=None,
              reference_type="", reference_id="", program=None, config=None,
              template_kind=None):
        # Never log phone/body/code (issue #4): masked number,
        # template name, and body length only. NotificationLog row
        # keeps the full record for authorized admin views.
        from apps.core.utils import mask_phone

        from .models import NotificationLog

        logger.info("[whatsapp:console] to=%s template=%s body_len=%s",
                    mask_phone(phone), template, len(body or ""))
        return NotificationLog.objects.create(
            user=user, program=program, phone=phone, template=template, body=body,
            payload=payload or {}, status=NotificationLog.Status.DEV,
            reference_type=reference_type, reference_id=str(reference_id or ""))


class WhatsAppCloudProvider:
    name = "cloud"

    def send(self, phone, template, body="", payload=None, user=None,
              reference_type="", reference_id="", program=None, config=None,
              template_kind=None):
        from .models import NotificationLog
        from .resolution import resolve_whatsapp

        config = config or resolve_whatsapp(program)
        log = NotificationLog.objects.create(
            user=user, program=program, phone=phone, template=template, body=body,
            payload=payload or {}, status=NotificationLog.Status.QUEUED,
            reference_type=reference_type, reference_id=str(reference_id or ""))
        if not (config.access_token and config.phone_number_id):
            log.status = NotificationLog.Status.FAILED
            log.error = ("Program WhatsApp enabled but access token / "
                         "phone number ID not configured"
                         if config.source == "program" else
                         "WhatsApp provider is not configured for this "
                         "environment/program; message not sent"
                         if config.source == "unresolved" else
                         "WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID "
                         "not configured")
            log.save(update_fields=["status", "error", "updated_at"])
            return log
        if template_kind not in TEMPLATE_SPECS:
            # No approved template for this internal notice; never
            # guess a template name Meta has not approved.
            log.status = NotificationLog.Status.FAILED
            log.error = (f"No approved WhatsApp template for "
                         f"{template_kind or template!r}; not sent")
            log.save(update_fields=["status", "error", "updated_at"])
            return log
        try:
            components = build_template_components(template_kind, payload)
        except ValueError as exc:
            log.status = NotificationLog.Status.FAILED
            log.error = str(exc)[:500]
            log.save(update_fields=["status", "error", "updated_at"])
            return log
        data = {
            "messaging_product": "whatsapp",
            "to": phone.lstrip("+"),
            "type": "template",
            "template": {"name": template,
                         "language": {"code": config.template_language},
                         "components": components},
        }
        req = urllib.request.Request(
            f"https://graph.facebook.com/{config.api_version}"
            f"/{config.phone_number_id}/messages",
            data=json.dumps(data).encode(),
            headers={"Authorization": f"Bearer {config.access_token}",
                     "Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 (fixed Meta host)
                result = json.loads(resp.read().decode())
            log.status = NotificationLog.Status.SENT
            log.provider_message_id = (result.get("messages") or [{}])[0].get("id", "")
        except Exception as exc:  # provider errors must never break signup
            log.status = NotificationLog.Status.FAILED
            detail = ""
            if hasattr(exc, "read"):
                try:
                    detail = exc.read().decode()[:1000]
                except Exception:
                    detail = ""
            log.error = f"{exc} {detail}".strip()[:1000]
        log.save(update_fields=["status", "provider_message_id", "error", "updated_at"])
        return log


def get_provider(program=None, config=None):
    """Provider for a program: its own WhatsApp account first, then
    the env account, then explicit console (local/staging only).
    An unresolved config goes to the cloud provider, which records
    a failed send instead of silently logging success. See
    resolution.py for the order."""
    from .resolution import resolve_whatsapp

    config = config or resolve_whatsapp(program)
    if config.source == "console":
        return ConsoleProvider()
    return WhatsAppCloudProvider()


def send_whatsapp(phone, template="", body="", payload=None, user=None,
                  reference_type="", reference_id="", program=None,
                  template_kind=None):
    """Send via the program's WhatsApp account when configured.

    Pass template_kind ("otp", "offer", ...) to resolve the template
    name from program config then env; `template` remains as the
    explicit/fallback name for backward compatibility.
    """
    from .resolution import resolve_template, resolve_whatsapp

    config = resolve_whatsapp(program)
    template = resolve_template(program, template_kind, fallback=template)
    from apps.core.utils import is_test_number
    if is_test_number(phone, program):
        # Fictional 555-01XX number: log only, never a real send,
        # even when the cloud provider is configured (staging).
        provider = ConsoleProvider()
    elif _force_console.get():
        provider = ConsoleProvider()
    else:
        provider = get_provider(program=program, config=config)
    log = provider.send(
        phone, template, body=body, payload=payload, user=user,
        reference_type=reference_type, reference_id=reference_id,
        program=program, config=config, template_kind=template_kind)
    # Mirror into the in-app inbox with the same actions (OTP and
    # channel tests excluded inside). Never breaks the send.
    from .app_notifications import mirror_whatsapp_send

    mirror_whatsapp_send(
        log, phone=phone, template=template, body=body,
        payload=payload, user=user, reference_type=reference_type,
        reference_id=reference_id, program=program,
        template_kind=template_kind)
    return log
