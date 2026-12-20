"""WhatsApp provider interface.

Dev/console provider (default): logs the message and records a
NotificationLog with status=dev. No real message is sent.

WhatsApp Cloud API provider (WHATSAPP_PROVIDER=cloud + token + phone-number-id
env vars): posts a template message to graph.facebook.com. This is a working
stub for the OTP template; free-form text outside the 24h window needs an
approved template in Meta Business Manager, so `send_text` also goes through
a template name when one is supplied.
"""
import json
import logging
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)


class ConsoleProvider:
    name = "console"

    def send(self, phone, template, body="", payload=None, user=None,
              reference_type="", reference_id=""):
        from .models import NotificationLog

        logger.info("[whatsapp:console] to=%s template=%s body=%s", phone, template, body)
        return NotificationLog.objects.create(
            user=user, phone=phone, template=template, body=body,
            payload=payload or {}, status=NotificationLog.Status.DEV,
            reference_type=reference_type, reference_id=str(reference_id or ""))


class WhatsAppCloudProvider:
    name = "cloud"

    def send(self, phone, template, body="", payload=None, user=None,
              reference_type="", reference_id=""):
        from .models import NotificationLog

        log = NotificationLog.objects.create(
            user=user, phone=phone, template=template, body=body,
            payload=payload or {}, status=NotificationLog.Status.QUEUED,
            reference_type=reference_type, reference_id=str(reference_id or ""))
        if not (settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID):
            log.status = NotificationLog.Status.FAILED
            log.error = "WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID not configured"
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
                         "language": {"code": settings.WHATSAPP_TEMPLATE_LANGUAGE},
                         "components": [{"type": "body", "parameters": params}] if params else []},
        }
        req = urllib.request.Request(
            f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}"
            f"/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages",
            data=json.dumps(data).encode(),
            headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}",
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


def get_provider():
    if getattr(settings, "WHATSAPP_PROVIDER", "console") == "cloud":
        return WhatsAppCloudProvider()
    return ConsoleProvider()


def send_whatsapp(phone, template, body="", payload=None, user=None,
                  reference_type="", reference_id=""):
    return get_provider().send(phone, template, body=body, payload=payload, user=user,
                               reference_type=reference_type, reference_id=reference_id)
