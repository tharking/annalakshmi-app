"""WhatsApp inbound webhook (STOP/START keyword handling).

Meta calls GET for the subscription handshake (hub.verify_token /
hub.challenge) and POSTs inbound messages signed with the app secret
(X-Hub-Signature-256). Routing: the payload's phone_number_id selects
the program whose channel config owns that WhatsApp number; its app
secret / verify token are used when set, else the deployment env
WHATSAPP_APP_SECRET / WHATSAPP_WEBHOOK_VERIFY_TOKEN. When a secret is
configured, unsigned/badly-signed POSTs are rejected; with no secret
configured at all the endpoint refuses POSTs outside DEBUG (never
trust unauthenticated opt-out/opt-in changes in production).

Keywords go via optin.handle_inbound_keyword; quick-reply button
taps (message.button.payload / interactive.button_reply.id) go via
inbound.handle_button_payload, which re-checks sender ownership.
Responses never echo family details.
"""
import hashlib
import hmac
import json

from django.conf import settings
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .inbound import handle_button_payload
from .optin import handle_inbound_keyword


class WhatsAppWebhookSerializer(serializers.Serializer):
    """Simplified inbound shape also accepted (signed) for testing:
    {phone, text, program_slug?}. Meta's entry/changes shape is the
    production format."""

    phone = serializers.CharField(required=False, allow_blank=True)
    text = serializers.CharField(required=False, allow_blank=True)
    program_slug = serializers.CharField(required=False, allow_blank=True)


def _program_for_phone_number_id(phone_number_id):
    if not phone_number_id:
        return None
    from apps.programs.models import ProgramChannelConfig

    config = ProgramChannelConfig.objects.filter(
        whatsapp_phone_number_id=str(phone_number_id)).select_related(
        "program").first()
    return config.program if config else None


def _secrets_for(program):
    app_secret = settings.WHATSAPP_APP_SECRET or ""
    verify_token = settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN or ""
    if program is not None:
        from apps.programs.models import ProgramChannelConfig

        config = ProgramChannelConfig.objects.filter(
            program=program).first()
        if config is not None:
            app_secret = config.get_secret("whatsapp_app_secret") \
                or app_secret
            verify_token = config.get_secret(
                "whatsapp_webhook_verify_token") or verify_token
    return app_secret, verify_token


def _signature_valid(request, app_secret):
    header = request.headers.get("X-Hub-Signature-256", "")
    if not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), request.body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[len("sha256="):], expected)


def _extract_messages(payload):
    """[(phone, text, phone_number_id, button_payload)] Meta/simplified."""
    messages = []
    if isinstance(payload, dict) and payload.get("phone"):
        text = payload.get("text") or ""
        if isinstance(text, dict):
            text = text.get("body", "")
        messages.append((payload["phone"], text, None,
                         payload.get("button_payload") or ""))
    for entry in (payload.get("entry") or []) if isinstance(payload, dict) else []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            phone_number_id = (value.get("metadata") or {}).get(
                "phone_number_id")
            for message in value.get("messages") or []:
                text = (message.get("text") or {}).get("body", "")
                button = (message.get("button") or {}).get("payload", "")
                if not button:
                    reply = ((message.get("interactive") or {})
                             .get("button_reply") or {})
                    button = reply.get("id", "")
                    text = text or reply.get("title", "")
                if message.get("from"):
                    messages.append((message["from"], text,
                                     phone_number_id, button))
    return messages


class WhatsAppWebhookView(APIView):
    """GET handshake + POST inbound messages at webhooks/whatsapp/."""

    serializer_class = WhatsAppWebhookSerializer
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        mode = request.query_params.get("hub.mode")
        token = request.query_params.get("hub.verify_token", "")
        challenge = request.query_params.get("hub.challenge", "")
        _, env_token = _secrets_for(None)
        valid = bool(token) and env_token and hmac.compare_digest(
            token, env_token)
        if not valid and token:
            from apps.programs.models import ProgramChannelConfig

            for config in ProgramChannelConfig.objects.all():
                configured = config.get_secret(
                    "whatsapp_webhook_verify_token")
                if configured and hmac.compare_digest(token, configured):
                    valid = True
                    break
        if mode == "subscribe" and valid:
            return HttpResponse(challenge, content_type="text/plain")
        return Response({"detail": "Verification failed."}, status=403)

    def post(self, request):
        try:
            payload = json.loads(request.body or b"{}")
        except (ValueError, TypeError):
            return Response({"detail": "Invalid JSON."}, status=400)
        messages = _extract_messages(payload)
        # Program routing: explicit slug (simplified shape) or the
        # receiving number's phone_number_id (Meta shape).
        program = None
        if isinstance(payload, dict) and payload.get("program_slug"):
            from apps.programs.models import Program

            program = Program.objects.filter(
                slug=payload["program_slug"]).first()
        if program is None:
            for _, _, phone_number_id, _btn in messages:
                program = _program_for_phone_number_id(phone_number_id)
                if program is not None:
                    break
        app_secret, _ = _secrets_for(program)
        if app_secret:
            if not _signature_valid(request, app_secret):
                return Response({"detail": "Invalid signature."},
                                status=403)
        elif not settings.DEBUG:
            return Response(
                {"detail": "Webhook secret not configured."}, status=503)
        # Delivery/read/failed statuses update trial-batch metrics.
        for entry in (payload.get("entry") or []) \
                if isinstance(payload, dict) else []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                for status_row in value.get("statuses") or []:
                    from .batches import record_delivery_status

                    errors = status_row.get("errors") or []
                    record_delivery_status(
                        phone=status_row.get("recipient_id", ""),
                        provider_message_id=status_row.get("id", ""),
                        status=status_row.get("status", ""),
                        error=str(errors[0]) if errors else "")
        results = []
        for phone, text, phone_number_id, button in messages:
            message_program = program or _program_for_phone_number_id(
                phone_number_id)
            result = (handle_button_payload(phone, button,
                                            program=message_program)
                      if button else
                      handle_inbound_keyword(phone, text,
                                             program=message_program))
            results.append({"action": result["action"],
                            "programs": result["programs"]})
        return Response({"processed": len(results), "results": results})
