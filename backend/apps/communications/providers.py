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
import re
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
    # Invite-engine template (docs/whatsapp-templates.md): name,
    # meals, shelter(s), date, elapsed-service phrase; one static
    # Open Annalakshmi URL button (no payload component). Config-
    # gated until Meta approves it; invites then fall back to the
    # approved offer template while inbox keeps three actions.
    "signup_invite": (5, 0),
    # Config-gated generic updates (blank default = inbox+push
    # only, no WhatsApp until Meta approves and the name is set).
    # signup_update: name, shelter(s), date, update summary.
    "signup_update": (4, 0),
    # organizer_alert: name, summary. account_update: name, summary.
    "organizer_alert": (2, 0),
    "account_update": (2, 0),
    # family_join_decision: name, family name, decision wording.
    "family_join_decision": (3, 0),
    # signup_pics_needed: name, shelter(s), date.
    "signup_pics_needed": (3, 0),
}

# Kinds whose WhatsApp template name is blank by default: they
# deliver inbox+push immediately and only reach WhatsApp once a
# template name is configured (Meta approval). Never borrow an
# unrelated approved template for these.
CONFIG_GATED_KINDS = {
    "signup_invite", "signup_update", "organizer_alert",
    "account_update", "family_join_decision", "signup_pics_needed",
}

# Business-initiated Signup messages: WhatsApp additionally needs
# the family opt-in policy (optin.can_send_business_message).
BUSINESS_KINDS = {
    "offer", "signup_invite", "confirmed", "reminder_1month",
    "reminder_1week", "replacement", "party_join",
    "service_completed", "signup_update", "signup_pics_needed",
}


def first_name(name, fallback="friend"):
    """Safe first name for a template variable (never a phone)."""
    from apps.core.utils import display_name

    cleaned = display_name(name or "", fallback="")
    return cleaned.split()[0] if cleaned.split() else fallback


def template_param_text(text, limit=280):
    """One Meta body variable from a longer notice: single line,
    no URLs (secure links never ride a template), bounded."""
    cleaned = re.sub(r"https?://\S+|annalakshmi://\S+", "", text or "")
    cleaned = " ".join(cleaned.split()).strip(" -")
    if len(cleaned) > limit:
        cleaned = cleaned[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return cleaned or "Please open the app for details."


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
        if not template or template_kind not in TEMPLATE_SPECS:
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



def _member_for_phone(phone):
    from apps.core.utils import normalize_phone
    from apps.families.models import FamilyMember

    normalized = normalize_phone(phone or "")
    if not normalized:
        return None
    return (FamilyMember.objects.filter(phone=normalized)
            .select_related("family", "user").first())


def whatsapp_eligibility(phone, template_kind=None, program=None,
                         template="", user=None, family=None,
                         reference_type="", whatsapp_kind=None,
                         whatsapp_block_reason=""):
    """(eligible, reason, resolved_template_name) for the WhatsApp
    leg only. Inbox+push are decoupled: a False here never stops
    the in-app notification (except minors, who get neither).

    WhatsApp goes only to an eligible adult: not a minor, not
    STOP/opted-out, not a blocked number, not a 555 test number
    on a live provider, business kinds only under the family
    opt-in policy, and only with a configured template whose kind
    is in TEMPLATE_SPECS. OTP and channel tests are the explicit
    exceptions (user-initiated / organizer's own phone).
    """
    from .resolution import resolve_template, resolve_whatsapp

    kind = template_kind or ""
    wa_kind = whatsapp_kind or kind
    resolved = resolve_template(program, wa_kind, fallback=template)
    if kind == "otp" or reference_type in ("otp", "channel_test"):
        return True, "", resolved
    if whatsapp_block_reason:
        return False, whatsapp_block_reason, resolved
    member = _member_for_phone(phone)
    if member is not None and (member.is_minor
                               or member.relationship == "child"):
        return False, "minor_no_adult_contact", resolved
    if not phone:
        return False, "no_phone", resolved
    if wa_kind not in TEMPLATE_SPECS:
        return False, "no_approved_template", resolved
    if not resolved:
        return False, "template_not_configured", resolved
    from apps.core.utils import is_test_number

    if is_test_number(phone, program) and not _force_console.get() \
            and resolve_whatsapp(program).source != "console":
        # 555-01XX: inbox yes, real WhatsApp never. In console
        # mode the simulated dev log is the local record.
        return False, "test_number", resolved
    if program is not None:
        from apps.programs.access import is_phone_blocked

        if is_phone_blocked(program, phone):
            return False, "number_blocked", resolved
    from .optin import (
        can_send_business_message,
        family_has_login,
        get_opt_in,
        is_manual_only,
        is_suppressed,
        strictness_for,
    )

    if is_suppressed(phone, program):
        return False, "opted_out", resolved
    fam = family or (member.family if member else None)
    if fam is None and user is not None:
        from apps.families.models import FamilyMember

        own = (FamilyMember.objects.filter(user=user)
               .select_related("family").first())
        fam = own.family if own else None
    if fam is not None and program is not None:
        record = get_opt_in(program, fam)
        if record is not None and record.status == "opted_out":
            return False, "opted_out", resolved
        if kind == "offer" and is_manual_only(program, fam):
            return False, "auto_scheduling_opt_out", resolved
        if kind in BUSINESS_KINDS:
            allowed, reason, _record = can_send_business_message(
                program, fam, phone=phone)
            if not allowed:
                return False, reason, resolved
        if kind == "intro" and strictness_for(program) == \
                "confirmation_required" and not family_has_login(fam) \
                and not (record is not None
                         and record.intro_sent_at is not None) \
                and (record is None
                     or record.status != "confirmed"):
            # Strict programs: even the welcome needs confirmation.
            return False, "opt_in_confirmation_required", resolved
    return True, "", resolved


def send_whatsapp(phone, template="", body="", payload=None, user=None,
                  reference_type="", reference_id="", program=None,
                  template_kind=None, family=None, dedupe_key="",
                  inbox_actions=None, whatsapp_kind=None,
                  whatsapp_block_reason="", deep_link=None):
    """Central notification dispatch: inbox+push decoupled from
    WhatsApp.

    Every notice (except OTP codes, channel tests, and minors)
    lands in the recipient's in-app inbox and attempts push,
    whatever the WhatsApp outcome. The WhatsApp leg sends only
    when whatsapp_eligibility passes; otherwise a blocked
    NotificationLog records why and nothing reaches Meta. A
    dedupe_key makes the whole dispatch idempotent per event:
    a repeat returns the first log and sends nothing again.

    template_kind is the notice kind (inbox kind + policy);
    whatsapp_kind overrides the template contract when WhatsApp
    must fall back to a different approved template (signup
    invites before signup_invite approval fall back to offer
    arity/buttons while the inbox keeps the invite actions).
    """
    from .resolution import resolve_whatsapp

    kind = template_kind or template or reference_type or "update"
    eligible, reason, resolved = whatsapp_eligibility(
        phone, template_kind=kind, program=program, template=template,
        user=user, family=family, reference_type=reference_type,
        whatsapp_kind=whatsapp_kind,
        whatsapp_block_reason=whatsapp_block_reason)
    if dedupe_key:
        from .models import AppNotification

        existing = (AppNotification.objects
                    .filter(dedupe_key=dedupe_key)
                    .select_related("notification_log").first())
        if existing is not None:
            prior = existing.notification_log
            # Inbox already delivered. Repeat is a no-op unless
            # WhatsApp was blocked then and is eligible now
            # (re-opt-in): then only the WhatsApp leg retries,
            # mirror dedupe keeps one inbox row / one push.
            if not eligible or prior is None or prior.status not in (
                    "blocked", "failed"):
                if prior is not None:
                    return prior
                from .models import NotificationLog

                return NotificationLog.objects.create(
                    user=user, program=program, phone=phone or "",
                    template=template or kind, body=body,
                    payload={"blocked_reason": "duplicate",
                             "dedupe_key": dedupe_key},
                    status=NotificationLog.Status.BLOCKED,
                    error="duplicate", reference_type=reference_type,
                    reference_id=str(reference_id or ""))
    config = resolve_whatsapp(program)
    wa_kind = whatsapp_kind or kind
    if eligible:
        from apps.core.utils import is_test_number

        if is_test_number(phone, program) or _force_console.get():
            provider = ConsoleProvider()
        else:
            provider = get_provider(program=program, config=config)
        log = provider.send(
            phone, resolved, body=body, payload=payload, user=user,
            reference_type=reference_type, reference_id=reference_id,
            program=program, config=config, template_kind=wa_kind)
    else:
        from .models import NotificationLog

        # Unknown template kinds keep the historical failed status
        # (a code/config error); policy/config gates are blocked.
        status = (NotificationLog.Status.FAILED
                  if reason == "no_approved_template"
                  else NotificationLog.Status.BLOCKED)
        log = NotificationLog.objects.create(
            user=user, program=program, phone=phone or "",
            template=resolved or template or kind, body=body,
            payload={**(payload or {}), "blocked_reason": reason},
            status=status, error=reason,
            reference_type=reference_type,
            reference_id=str(reference_id or ""))
    # Inbox + push, always (OTP / channel test / minor excluded
    # inside). Never breaks the dispatch.
    from .app_notifications import mirror_whatsapp_send

    mirror_whatsapp_send(
        log, phone=phone, template=resolved or template, body=body,
        payload=payload, user=user, reference_type=reference_type,
        reference_id=reference_id, program=program,
        template_kind=kind, family=family, dedupe_key=dedupe_key,
        inbox_actions=inbox_actions, deep_link=deep_link)
    return log
