"""In-app notifications mirroring WhatsApp messages.

Every WhatsApp send (except OTP codes and channel tests) also
lands in the recipient's in-app inbox with the same buttons.
Tapping a button in the app runs the exact WhatsApp quick-reply
handler (`inbound.handle_button_payload`), and a WhatsApp tap
marks the inbox row actioned — whichever channel acts first
wins, the other is a no-op. That is the dedupe rule.

Privacy / policy choices, deliberately narrower than "copy
everything":
- OTP codes are never mirrored (an inbox copy would defeat the
  code and leak it to anyone holding the signed-in phone).
- Policy-blocked WhatsApp attempts (STOP / opted out / manual-
  only offers / minor with no adult contact) are not mirrored:
  mirroring them would bypass the opt-out the family chose.
  Their state is already visible on Home / Signups.
- Secure action links and any URL are stripped from the stored
  body; the inbox deep-links inside the signed-in app instead.
- Push is a separate opt-in from WhatsApp. Test (555) numbers
  get the inbox but never an external push.
- Blocked numbers keep sign-in/history/inbox, but signup
  actions still fail in the shared handler (number_blocked).
"""
import json
import logging
import re
import urllib.request

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

# Kinds that must never appear in the inbox.
NEVER_MIRROR_KINDS = {"otp"}
NEVER_MIRROR_REFERENCES = {"otp", "channel_test"}

TITLES = {
    "intro": "Welcome to Annalakshmi",
    "offer": "A Signup is available for your family",
    "signup_invite": "A Signup is available for your family",
    "invite_expired": "Signup invite expired",
    "confirmed": "Signup update",
    "reminder_1month": "Signup reminder",
    "reminder_1week": "Signup reminder this week",
    "replacement": "Coverage needed for a Signup",
    "family_invite": "You were added to a family",
    "family_join": "Family join request",
    "family_join_request": "Family join request",
    "party_join": "Cooking party update",
    "service_completed": "Thank you for serving",
    "volunteer_claimed": "Volunteer record claimed",
    "signup_confirmed": "New Signup confirmed",
    "phone_change": "Phone number changed",
}

ACTION_LABELS = {
    ("intro", "yes"): "Yes, stay in",
    ("intro", "manual"): "Manual only",
    ("intro", "leave"): "Leave program",
    ("offer", "accept"): "Yes, we can serve",
    ("offer", "decline"): "Not available",
    ("signup_invite", "accept"): "Yes, we can serve",
    ("signup_invite", "other_date"): "Other date",
    ("signup_invite", "skip"): "Skip",
    ("reminder_1month", "confirm"): "Confirm",
    ("reminder_1month", "substitute"): "Need substitute",
    ("reminder_1week", "confirm"): "Confirm",
    ("reminder_1week", "substitute"): "Need substitute",
    ("replacement", "cover"): "Yes, we can cover",
    ("replacement", "decline"): "Not available",
    ("family_invite", "confirm"): "Confirm my number",
    ("family_invite", "stop"): "Stop messages",
    ("family_join", "approve"): "Approve",
    ("family_join", "decline"): "Decline",
}

_URL = re.compile(r"https?://\S+|annalakshmi://\S+")


def sanitize_body(body):
    """Strip URLs (secure action links carry bearer tokens) and
    the phone-only-volunteer link sentence around them."""
    text = _URL.sub("", body or "")
    text = re.sub(r"No app needed[^\n]*", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _parse_payload(payload):
    parts = (payload or "").split(":", 4)
    if len(parts) != 5 or parts[0] != "annalakshmi" or parts[1] != "v1":
        return None
    return parts[2], parts[3], parts[4]


def _actions_from_payload(payload):
    actions = []
    for raw in (payload or {}).get("button_payloads") or []:
        parsed = _parse_payload(str(raw))
        if not parsed:
            continue
        kind, action, _ref = parsed
        actions.append({
            "kind": kind, "action": action,
            "label": ACTION_LABELS.get(
                (kind, action), action.replace("_", " ").title()),
            "payload": str(raw),
        })
    return actions


def _deep_link(kind, reference_type, reference_id):
    if kind in ("offer", "signup_invite", "invite_expired",
                "reminder_1month", "reminder_1week",
                "replacement"):
        return {"route": "signups", "params": {"filter": "needs"}}
    if kind in ("confirmed", "service_completed", "signup_confirmed"):
        return {"route": "signups", "params": {"filter": "mine"}}
    if kind == "party_join":
        return {"route": "signups", "params": {"filter": "mine"}}
    if kind in ("family_invite", "family_join", "family_join_request"):
        return {"route": "family_profile", "params": {}}
    if kind == "volunteer_claimed":
        return {"route": "manage", "params": {}}
    if kind in ("intro", "phone_change"):
        return {"route": "profile", "params": {}}
    return {"route": "notifications", "params": {}}


def _recipient(phone, user):
    """(user, family, member) for a WhatsApp recipient phone."""
    from apps.core.utils import normalize_phone
    from apps.families.models import FamilyMember

    normalized = normalize_phone(phone or "")
    member = None
    if normalized:
        member = (FamilyMember.objects.filter(phone=normalized)
                  .select_related("family", "user").first())
    if member is not None and member.is_minor:
        return None, None, None  # minors never get notifications
    resolved_user = user or (member.user if member else None)
    family = member.family if member else None
    return resolved_user, family, member


def mirror_whatsapp_send(log, *, phone, template="", body="",
                         payload=None, user=None, reference_type="",
                         reference_id="", program=None,
                         template_kind=None):
    """Create the inbox row for one WhatsApp send. Never raises:
    a notification failure must not break the WhatsApp send."""
    try:
        kind = template_kind or template or reference_type or "update"
        if kind in NEVER_MIRROR_KINDS:
            return None
        if reference_type in NEVER_MIRROR_REFERENCES:
            return None
        if log is not None and getattr(log, "status", "") == "blocked":
            return None
        recipient_user, family, _member = _recipient(phone, user)
        if family is None and recipient_user is None and not phone:
            return None
        from apps.core.utils import normalize_phone

        from .models import AppNotification

        notification, created = AppNotification.objects.get_or_create(
            notification_log=log,
            defaults={
                "recipient_user": recipient_user,
                "recipient_phone": normalize_phone(phone or ""),
                "family": family,
                "program": program,
                "kind": kind,
                "title": TITLES.get(kind, "Annalakshmi update"),
                "body": sanitize_body(body),
                "actions": _actions_from_payload(payload),
                "deep_link": _deep_link(kind, reference_type,
                                        reference_id),
                "reference_type": reference_type or "",
                "reference_id": str(reference_id or ""),
            })
        if created:
            send_push(notification)
        return notification
    except Exception:  # inbox must never break messaging
        logger.exception("app notification mirror failed")
        return None


def visible_notifications(user):
    """Inbox rows a signed-in user may see.

    Their own rows, rows addressed to their phone, and rows for
    their family (one number, one family: any adult number signs
    into the same family account). Rows addressed to a specific
    other user (organizer claim notices, phone-change notices)
    stay private to that user.
    """
    from django.db.models import Q

    from apps.core.utils import normalize_phone
    from apps.families.models import FamilyMember

    from .models import AppNotification

    phone = normalize_phone(getattr(user, "phone", "") or "")
    member = (FamilyMember.objects.filter(user=user)
              .select_related("family").first())
    if member is None and phone:
        member = (FamilyMember.objects.filter(phone=phone)
                  .select_related("family").first())
    family_id = member.family_id if member else None
    query = Q(recipient_user=user)
    if phone:
        query |= Q(recipient_phone=phone, recipient_user__isnull=True)
    if family_id:
        query |= Q(family_id=family_id, recipient_user__isnull=True)
        # Family rows addressed to a family member's login are
        # still family business; organizer-only kinds are not.
        query |= Q(family_id=family_id,
                   kind__in=["offer", "signup_invite", "confirmed",
                      "reminder_1month",
                             "reminder_1week", "replacement",
                             "party_join", "service_completed",
                             "intro", "family_invite", "family_join",
                             "family_join_request"])
    return AppNotification.objects.filter(query).distinct()


def mark_payload_actioned(phone, payload, channel="whatsapp",
                          result=""):
    """WhatsApp tap resolved an action: close the inbox copies."""
    from apps.core.utils import normalize_phone

    from .models import AppNotification

    parsed = _parse_payload(payload)
    if not parsed:
        return 0
    kind, action, _ref = parsed
    now = timezone.now()
    rows = AppNotification.objects.filter(
        recipient_phone=normalize_phone(phone or ""),
        actioned_at__isnull=True)
    updated = 0
    for row in rows:
        if any(a.get("payload") == payload for a in row.actions or []):
            row.actioned_at = now
            row.action_taken = action
            row.action_channel = channel
            if row.read_at is None:
                row.read_at = now
            row.save(update_fields=[
                "actioned_at", "action_taken", "action_channel",
                "read_at", "updated_at"])
            updated += 1
    return updated


def perform_action(notification, user, action):
    """Run one inbox button through the WhatsApp handler.

    Returns (result_dict, already_done). The row lock plus
    actioned_at check is the cross-channel dedupe: a second tap
    (app or WhatsApp) after the first resolves is a no-op.
    """
    from .inbound import handle_button_payload
    from .models import AppNotification

    chosen = next((a for a in notification.actions or []
                   if a.get("action") == action), None)
    if chosen is None:
        return {"action": "unknown_action"}, False
    with transaction.atomic():
        row = (AppNotification.objects.select_for_update()
               .get(pk=notification.pk))
        if row.actioned_at is not None:
            return {"action": "already_done",
                    "action_taken": row.action_taken,
                    "action_channel": row.action_channel}, True
        # Act as the addressed number: the handler re-checks that
        # the phone belongs to the family the reference belongs
        # to, exactly as for a WhatsApp tap.
        result = handle_button_payload(
            row.recipient_phone, chosen["payload"],
            program=row.program)
        outcome = result.get("action", "")
        if outcome.startswith("ignored"):
            return result, False
        now = timezone.now()
        row.actioned_at = now
        row.action_taken = action
        row.action_channel = "app"
        if row.read_at is None:
            row.read_at = now
        row.save(update_fields=[
            "actioned_at", "action_taken", "action_channel",
            "read_at", "updated_at"])
        # Same payload mirrored to other family numbers closes too.
        mark_payload_actioned(row.recipient_phone, chosen["payload"],
                              channel="app", result=outcome)
        return result, False


def send_push(notification):
    """Best-effort Expo push. No-op without devices/preference,
    for test numbers, or before native builds exist."""
    try:
        from apps.core.utils import is_test_number

        from .models import AppNotificationPreference, PushDevice

        if notification.recipient_user_id is None:
            notification.push_status = "no_device"
            notification.save(update_fields=["push_status", "updated_at"])
            return "no_device"
        if is_test_number(notification.recipient_phone,
                          notification.program):
            notification.push_status = "test_number"
            notification.save(update_fields=["push_status", "updated_at"])
            return "test_number"
        pref = AppNotificationPreference.objects.filter(
            user_id=notification.recipient_user_id).first()
        if pref is not None and not pref.push_enabled:
            notification.push_status = "opted_out"
            notification.save(update_fields=["push_status", "updated_at"])
            return "opted_out"
        devices = list(PushDevice.objects.filter(
            user_id=notification.recipient_user_id, enabled=True))
        if not devices:
            notification.push_status = "no_device"
            notification.save(update_fields=["push_status", "updated_at"])
            return "no_device"
        messages = [{
            "to": device.expo_push_token,
            "title": notification.title,
            "body": notification.body[:180],
            "sound": "default",
            "data": {
                "notification_id": str(notification.id),
                "deep_link": notification.deep_link,
            },
        } for device in devices]
        req = urllib.request.Request(
            "https://exp.host/--/api/v2/push/send",
            data=json.dumps(messages).encode(),
            headers={"Content-Type": "application/json",
                     "Accept": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 (fixed Expo host)
            result = json.loads(resp.read().decode())
        tickets = result.get("data") or []
        ok = any(t.get("status") == "ok" for t in tickets)
        # DeviceNotRegistered: stop pushing to dead tokens.
        for device, ticket in zip(devices, tickets, strict=False):
            details = ticket.get("details") or {}
            if details.get("error") == "DeviceNotRegistered":
                device.enabled = False
                device.save(update_fields=["enabled", "updated_at"])
        notification.push_status = "sent" if ok else "failed"
        notification.save(update_fields=["push_status", "updated_at"])
        return notification.push_status
    except Exception:
        logger.exception("expo push failed")
        try:
            notification.push_status = "failed"
            notification.save(update_fields=["push_status", "updated_at"])
        except Exception:
            pass
        return "failed"
