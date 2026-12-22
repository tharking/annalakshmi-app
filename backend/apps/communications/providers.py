"""WhatsApp provider interface.

Dev/console provider (default): logs the message and records a
NotificationLog with status=dev. No real message is sent.

WhatsApp Cloud API provider (WHATSAPP_PROVIDER=cloud + token + phone-number-id
env vars): posts a template message to graph.facebook.com. This is a working
stub for the OTP template; free-form text outside the 24h window needs an
approved template in Meta Business Manager, so `send_text` also goes through
a template name when one is supplied.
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


class ConsoleProvider:
    name = "console"

    def send(self, phone, template, body="", payload=None, user=None,
              reference_type="", reference_id="", program=None, config=None):
        from .models import NotificationLog

        logger.info("[whatsapp:console] to=%s template=%s body=%s", phone, template, body)
        return NotificationLog.objects.create(
            user=user, program=program, phone=phone, template=template, body=body,
            payload=payload or {}, status=NotificationLog.Status.DEV,
            reference_type=reference_type, reference_id=str(reference_id or ""))


class WhatsAppCloudProvider:
    name = "cloud"

    def send(self, phone, template, body="", payload=None, user=None,
              reference_type="", reference_id="", program=None, config=None):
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
                         "WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID "
                         "not configured")
            log.save(update_fields=["status", "error", "updated_at"])
            return log
        # Template message; OTP code (if any) is payload["code"] as body param 1.
        params = []
        if payload and payload.get("code"):
            params = [{"type": "text", "text": str(payload["code"])}]
        data = {
            "messaging_product": "whatsapp",
            "to": phone.lstrip("+"),
            "type": "template",
            "template": {"name": template,
                         "language": {"code": config.template_language},
                         "components": [{"type": "body", "parameters": params}] if params else []},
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
            log.error = str(exc)[:500]
        log.save(update_fields=["status", "provider_message_id", "error", "updated_at"])
        return log


def get_provider(program=None, config=None):
    """Provider for a program: its own WhatsApp account first, then
    the env account, then console. See resolution.py for the order."""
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
    if _force_console.get():
        return ConsoleProvider().send(
            phone, template, body=body, payload=payload, user=user,
            reference_type=reference_type, reference_id=reference_id,
            program=program, config=config)
    return get_provider(program=program, config=config).send(
        phone, template, body=body, payload=payload, user=user,
        reference_type=reference_type, reference_id=reference_id,
        program=program, config=config)
