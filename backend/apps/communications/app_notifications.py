"""In-app notifications, decoupled from WhatsApp delivery.

Every notice (except OTP codes, channel tests, and minors) lands
in the recipient's in-app inbox with the same buttons and
attempts push, whether or not WhatsApp was eligible/sent.
Tapping a button in the app runs the exact WhatsApp quick-reply
handler (`inbound.handle_button_payload`), and a WhatsApp tap
marks the inbox row actioned — whichever channel acts first
wins, the other is a no-op. That is the dedupe rule.

Privacy / policy choices, deliberately narrower than "copy
everything":
- OTP codes are never mirrored (an inbox copy would defeat the
  code and leak it to anyone holding the signed-in phone).
- WhatsApp opt-outs (STOP / profile off / manual-only) gate the
  WhatsApp leg only, never the inbox/push: turning WhatsApp off
  must not silence the app the family still signs into. Minors
  get neither channel.
- Secure action links and any URL are stripped from the stored
  body; the inbox deep-links inside the signed-in app instead.
- Push is a separate opt-in from WhatsApp. Test (555) numbers
  get the inbox but never an external push. Family kinds push
  to every adult family member with a device; organizer and
  personal kinds push directly to the recipient only.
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
    "party_join": "Signup update",  # historical rows only
    "service_completed": "Thank you for serving",
    "volunteer_claimed": "Volunteer record claimed",
    "signup_confirmed": "New Signup confirmed",
    "phone_change": "Phone number changed",
    "signup_update": "Signup update",
    "signup_pics_needed": "Pictures needed for your Signup",
    "organizer_alert": "Organizer update",
    "account_update": "Account update",
    "family_join_decision": "Family join update",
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


SIGNUP_SECTIONS = {
    "overview", "people", "shelters", "menu", "supplies",
    "contributions", "invites", "cooking", "delivery", "photos",
    "post", "wrapup", "substitute",
}
# Plain action words a link may name -> canonical section. The
# mobile landing resolves the same aliases in section params
# (signupDetailLink.ts), so a link naming an action always
# lands on the Signup detail with that action page on top and
# Back returns to the detail (Kamal, Jan 1 2027).
SIGNUP_SECTION_ALIASES = {
    "host": "people", "team": "people", "roles": "people",
    "shelter": "shelters", "invite": "invites",
    "pickup": "cooking", "pics": "photos", "pictures": "photos",
    "thankyou": "post", "thank-you": "post", "thank_you": "post",
    "complete": "wrapup", "wrap-up": "wrapup",
}


def signup_deep_link(shift_id, section="overview"):
    """Exact Signup landing (never a filtered list guess)."""
    if not shift_id:
        return None
    section = SIGNUP_SECTION_ALIASES.get(section, section)
    if section not in SIGNUP_SECTIONS:
        section = "overview"
    return {"route": "signup_detail",
            "params": {"shift_id": str(shift_id), "section": section}}


FAMILY_SECTIONS = {
    "overview", "members", "details", "shelters", "auto",
    "history", "invites", "notifications",
}
SHELTER_SECTIONS = {
    "overview", "address", "signups", "history", "rotation",
    "menus", "edit", "closure",
}


def family_deep_link(family_id, section="overview"):
    """Exact Family details landing (section subpage on top)."""
    if not family_id:
        return None
    if section not in FAMILY_SECTIONS:
        section = "overview"
    return {"route": "family_detail",
            "params": {"family_id": str(family_id),
                       "section": section}}


def shelter_deep_link(shelter_id, section="overview"):
    """Exact Shelter details landing (section subpage on top)."""
    if not shelter_id:
        return None
    if section not in SHELTER_SECTIONS:
        section = "overview"
    return {"route": "shelter_detail",
            "params": {"shelter_id": str(shelter_id),
                       "section": section}}


def _section_for(kind, reference_type):
    if reference_type == "shift_menu":
        return "menu"
    if reference_type == "shift_supplies":
        return "supplies"
    if reference_type in ("shift_unlinked", "shift_relinked"):
        return "shelters"
    if reference_type == "shift_thank_you_flag":
        return "post"
    if reference_type in ("shift_photo", "waiting_for_pics_nudge") \
            or kind == "signup_pics_needed":
        return "photos"
    if reference_type == "delivery_run":
        return "delivery"
    if reference_type in ("party_join_request", "shift_application",
                          "signup_invite_link") or kind in (
            "offer", "signup_invite", "invite_expired", "party_join"):
        return "invites"
    if kind == "service_completed":
        return "post"
    if kind == "replacement" \
            or reference_type == "replacement_request":
        return "substitute"
    if kind in ("confirmed", "signup_confirmed",
                "reminder_1month", "reminder_1week"):
        return "people"
    return "overview"


def _resolve_shift_id(reference_type, reference_id):
    """Reference row -> primary Signup id, when it names one.

    References are historical: offers/applications/replacements/
    join requests/invite links resolve through their Signup;
    shift-shaped references carry the Signup id directly (linked
    shelters resolve to the primary). Deleted/unknown rows return
    None and the caller falls back to the old list route.
    """
    if not reference_id:
        return None
    try:
        from apps.shifts.models import (
            DeliveryRun,
            JoinRequest,
            ReplacementRequest,
            Shift,
            ShiftApplication,
            ShiftOffer,
            SignupInviteLink,
        )

        def primary(shift):
            if shift is None:
                return None
            return str(shift.primary_shift_id or shift.id)

        if reference_type in (
                "shift", "shift_menu", "shift_supplies", "shift_photo",
                "shift_unlinked", "shift_relinked",
                "shift_thank_you_flag", "waiting_for_pics_nudge",
                "sunday_exception", "organizer_alert"):
            shift = Shift.objects.filter(pk=reference_id).first()
            return primary(shift)
        if reference_type == "shift_offer":
            offer = (ShiftOffer.objects.filter(pk=reference_id)
                     .select_related("shift").first())
            return primary(offer.shift if offer else None)
        if reference_type == "shift_application":
            row = (ShiftApplication.objects.filter(pk=reference_id)
                   .select_related("shift").first())
            return primary(row.shift if row else None)
        if reference_type == "replacement_request":
            row = (ReplacementRequest.objects.filter(pk=reference_id)
                   .select_related("shift").first())
            return primary(row.shift if row else None)
        if reference_type == "party_join_request":
            row = (JoinRequest.objects.filter(pk=reference_id)
                   .select_related("party__shift").first())
            return primary(row.party.shift if row and row.party_id else None)
        if reference_type == "signup_invite_link":
            row = (SignupInviteLink.objects.filter(pk=reference_id)
                   .select_related("shift").first())
            return primary(row.shift if row else None)
        if reference_type == "delivery_run":
            # Callers pass the primary Signup id for delivery
            # notices; accept a run id too.
            shift = Shift.objects.filter(pk=reference_id).first()
            if shift is not None:
                return primary(shift)
            run = (DeliveryRun.objects.filter(pk=reference_id)
                   .select_related("shift").first())
            return primary(run.shift if run else None)
    except Exception:  # bad uuid / deleted row: list fallback
        return None
    return None


def _deep_link(kind, reference_type, reference_id, shift_id=None,
               section=None):
    if kind == "volunteer_claimed" or reference_type == "claim_event":
        return {"route": "volunteers",
                "params": {"filter": "matched_check"}}
    exact = signup_deep_link(
        shift_id or _resolve_shift_id(reference_type, reference_id),
        section or _section_for(kind, reference_type))
    if exact:
        return exact
    if reference_type == "family" and reference_id:
        return family_deep_link(reference_id, section or "overview")
    if reference_type == "shelter" and reference_id:
        return shelter_deep_link(reference_id, section or "overview")
    if reference_type == "family_join_request" and reference_id:
        try:
            from apps.families.models import FamilyJoinRequest

            join = FamilyJoinRequest.objects.filter(
                pk=reference_id).first()
            if join is not None:
                return family_deep_link(
                    join.target_family_id, "invites")
        except Exception:
            pass
    if kind in ("offer", "signup_invite", "invite_expired",
                "reminder_1month", "reminder_1week",
                "replacement"):
        return {"route": "signups", "params": {"filter": "needs"}}
    if kind in ("confirmed", "service_completed", "signup_confirmed",
                "signup_update", "signup_pics_needed",
                "organizer_alert", "party_join"):
        return {"route": "signups", "params": {"filter": "mine"}}
    if kind in ("family_invite", "family_join", "family_join_request",
                "family_join_decision"):
        return {"route": "family_profile", "params": {}}
    if kind in ("intro", "phone_change", "account_update"):
        return {"route": "profile", "params": {}}
    return {"route": "notifications", "params": {}}


def resolved_deep_link(notification):
    """Stored link, upgraded for rows written before exact Signup
    landings existed (their reference still names the Signup)."""
    stored = notification.deep_link or {}
    if stored.get("route") in (
            "signup_detail", "family_detail", "shelter_detail"):
        return stored
    upgraded = _deep_link(
        notification.kind, notification.reference_type,
        notification.reference_id)
    return upgraded if upgraded.get("route") in (
        "signup_detail", "family_detail", "shelter_detail") else stored


def _recipient(phone, user):
    """(user, family, member) for a WhatsApp recipient phone."""
    from apps.core.utils import normalize_phone
    from apps.families.models import FamilyMember

    normalized = normalize_phone(phone or "")
    member = None
    if normalized:
        member = (FamilyMember.objects.filter(phone=normalized)
                  .select_related("family", "user").first())
    if member is not None and (member.is_minor
                               or member.relationship == "child"):
        return None, None, None  # minors never get notifications
    resolved_user = user or (member.user if member else None)
    family = member.family if member else None
    return resolved_user, family, member


def mirror_whatsapp_send(log, *, phone, template="", body="",
                         payload=None, user=None, reference_type="",
                         reference_id="", program=None,
                         template_kind=None, family=None,
                         dedupe_key="", inbox_actions=None,
                         deep_link=None):
    """Create the inbox row (+push) for one notice, whatever the
    WhatsApp outcome was. Never raises: a notification failure
    must not break the dispatch. A dedupe_key makes repeats a
    no-op (first inbox row wins, no second push)."""
    try:
        kind = template_kind or template or reference_type or "update"
        if kind in NEVER_MIRROR_KINDS:
            return None
        if reference_type in NEVER_MIRROR_REFERENCES:
            return None
        recipient_user, resolved_family, _member = _recipient(phone, user)
        family = family or resolved_family
        # Minor phone: _recipient resolves nobody; never mirror.
        from apps.core.utils import normalize_phone as _np
        from apps.families.models import FamilyMember as _FM

        _m = (_FM.objects.filter(phone=_np(phone or "")).first()
              if phone else None)
        if _m is not None and (_m.is_minor
                               or _m.relationship == "child"):
            return None
        if family is None and recipient_user is None and not phone:
            return None
        from apps.core.utils import normalize_phone

        from .models import AppNotification

        if dedupe_key:
            existing = AppNotification.objects.filter(
                dedupe_key=dedupe_key).first()
            if existing is not None:
                return existing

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
                "actions": (inbox_actions
                            if inbox_actions is not None
                            else _actions_from_payload(payload)),
                "dedupe_key": dedupe_key or "",
                "deep_link": deep_link or _deep_link(
                    kind, reference_type, reference_id),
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
                             "signup_update", "signup_pics_needed",
                             "intro", "family_invite", "family_join",
                             "family_join_request",
                             "family_join_decision"])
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


# Kinds that are family business: push fans out to every adult
# family member with a device, not only the adult contact the
# WhatsApp message was addressed to. Anything else (organizer
# notices like volunteer_claimed / signup_confirmed, personal
# notices like phone_change) pushes directly to the recipient
# user only, never to their family.
FAMILY_PUSH_KINDS = {
    "offer", "signup_invite", "invite_expired", "confirmed",
    "reminder_1month", "reminder_1week", "replacement",
    "party_join", "service_completed", "intro", "family_invite",
    "family_join", "family_join_request",
}

EXPO_PUSH_SEND_URL = "https://exp.host/--/api/v2/push/send"
EXPO_PUSH_RECEIPTS_URL = "https://exp.host/--/api/v2/push/getReceipts"
# Expo caps one send request at 100 messages, receipts at 1000 ids.
_EXPO_SEND_CHUNK = 100
_EXPO_RECEIPT_CHUNK = 1000


def _expo_headers():
    """Expo push API headers. EXPO_ACCESS_TOKEN (env, optional)
    is required only when the Expo project enforces push
    security; send it whenever configured."""
    from django.conf import settings

    headers = {"Content-Type": "application/json",
               "Accept": "application/json"}
    token = getattr(settings, "EXPO_ACCESS_TOKEN", "") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _expo_post(url, payload):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers=_expo_headers(), method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 (fixed Expo host)
        return json.loads(resp.read().decode())


def _push_target_users(notification):
    """[(user, phone)] who should get this push.

    Family kinds: every adult member of the family who has a
    login (minors never), plus the addressed recipient when they
    are not already in that set. Other kinds: the recipient user
    directly (organizer notices stay with the organizer).
    """
    targets = {}
    if (notification.family_id
            and notification.kind in FAMILY_PUSH_KINDS):
        from apps.families.models import FamilyMember

        members = (FamilyMember.objects
                   .filter(family_id=notification.family_id,
                           user__isnull=False)
                   .select_related("user"))
        for member in members:
            if member.is_minor:
                continue
            targets[member.user_id] = (member.user, member.phone)
    if notification.recipient_user_id is not None:
        targets.setdefault(
            notification.recipient_user_id,
            (notification.recipient_user,
             notification.recipient_phone))
    return list(targets.values())


def _set_push_status(notification, status):
    notification.push_status = status
    notification.save(update_fields=["push_status", "updated_at"])
    return status


def send_push(notification):
    """Best-effort Expo push. No-op without devices/preference,
    for test numbers, or before native builds exist.

    Family notifications push to all adult family members with
    devices (each person's own push preference and test-number
    status respected); organizer/personal notices push directly
    to the recipient. Accepted ticket ids are stored as
    PushTicket rows for the receipts cron."""
    try:
        from apps.core.utils import is_test_number

        from .models import AppNotificationPreference, PushDevice, PushTicket

        targets = _push_target_users(notification)
        if not targets:
            if is_test_number(notification.recipient_phone,
                              notification.program):
                return _set_push_status(notification, "test_number")
            return _set_push_status(notification, "no_device")
        prefs = {
            pref.user_id: pref.push_enabled
            for pref in AppNotificationPreference.objects.filter(
                user_id__in=[user.id for user, _phone in targets])}
        eligible_ids = []
        saw_test_number = False
        saw_opted_out = False
        for user, phone in targets:
            if is_test_number(phone or notification.recipient_phone,
                              notification.program):
                saw_test_number = True
                continue
            if prefs.get(user.id, True) is False:
                saw_opted_out = True
                continue
            eligible_ids.append(user.id)
        if not eligible_ids:
            if saw_opted_out and not saw_test_number:
                return _set_push_status(notification, "opted_out")
            if saw_test_number and not saw_opted_out:
                return _set_push_status(notification, "test_number")
            return _set_push_status(notification, "opted_out")
        devices = []
        seen_tokens = set()
        for device in PushDevice.objects.filter(
                user_id__in=eligible_ids, enabled=True):
            if device.expo_push_token in seen_tokens:
                continue
            seen_tokens.add(device.expo_push_token)
            devices.append(device)
        if not devices:
            return _set_push_status(notification, "no_device")
        messages = [{
            "to": device.expo_push_token,
            "title": notification.title,
            "body": notification.body[:180],
            "sound": "default",
            # Android channel created at app launch (mobile
            # configurePushPresentation); high priority so signup
            # offers/reminders are not batched by Doze.
            "channelId": "default",
            "priority": "high",
            "data": {
                "notification_id": str(notification.id),
                "deep_link": resolved_deep_link(notification),
            },
        } for device in devices]
        ok = False
        for start in range(0, len(messages), _EXPO_SEND_CHUNK):
            chunk_devices = devices[start:start + _EXPO_SEND_CHUNK]
            result = _expo_post(
                EXPO_PUSH_SEND_URL,
                messages[start:start + _EXPO_SEND_CHUNK])
            tickets = result.get("data") or []
            for device, ticket in zip(
                    chunk_devices, tickets, strict=False):
                if not isinstance(ticket, dict):
                    continue
                if ticket.get("status") == "ok" and ticket.get("id"):
                    ok = True
                    PushTicket.objects.get_or_create(
                        ticket_id=str(ticket["id"]),
                        defaults={"notification": notification,
                                  "device": device})
                details = ticket.get("details") or {}
                if details.get("error") == "DeviceNotRegistered":
                    # Stop pushing to dead tokens.
                    device.enabled = False
                    device.save(
                        update_fields=["enabled", "updated_at"])
        return _set_push_status(
            notification, "sent" if ok else "failed")
    except Exception:
        logger.exception("expo push failed")
        try:
            return _set_push_status(notification, "failed")
        except Exception:
            return "failed"


def fetch_push_receipts(*, limit=1000, min_age_minutes=15):
    """Fetch Expo receipts for pending push tickets.

    Cron-ready (management command fetch_push_receipts): Expo
    recommends waiting ~15 minutes after send and keeps receipts
    ~24 hours, so run this every 15-30 minutes. Receipt errors
    mark the ticket, DeviceNotRegistered disables the device,
    and a notification whose tickets all resolve ok becomes
    push_status=delivered (all error: failed). Returns counts.
    """
    from datetime import timedelta

    from .models import PushTicket

    cutoff = timezone.now() - timedelta(minutes=min_age_minutes)
    pending = list(
        PushTicket.objects.filter(
            status=PushTicket.Status.PENDING,
            created_at__lte=cutoff)
        .select_related("device", "notification")
        .order_by("created_at")[:limit])
    counts = {"checked": 0, "ok": 0, "error": 0, "missing": 0}
    if not pending:
        return counts
    touched_notifications = {}
    for start in range(0, len(pending), _EXPO_RECEIPT_CHUNK):
        chunk = pending[start:start + _EXPO_RECEIPT_CHUNK]
        result = _expo_post(
            EXPO_PUSH_RECEIPTS_URL,
            {"ids": [row.ticket_id for row in chunk]})
        receipts = result.get("data") or {}
        now = timezone.now()
        for row in chunk:
            receipt = receipts.get(row.ticket_id)
            if not isinstance(receipt, dict):
                counts["missing"] += 1
                continue
            counts["checked"] += 1
            row.receipt_checked_at = now
            if receipt.get("status") == "ok":
                row.status = PushTicket.Status.OK
                row.error_code = ""
                counts["ok"] += 1
            else:
                row.status = PushTicket.Status.ERROR
                row.error_code = str(
                    (receipt.get("details") or {}).get("error")
                    or "unknown")[:80]
                counts["error"] += 1
                if (row.error_code == "DeviceNotRegistered"
                        and row.device_id and row.device.enabled):
                    row.device.enabled = False
                    row.device.save(
                        update_fields=["enabled", "updated_at"])
            row.save(update_fields=[
                "status", "error_code", "receipt_checked_at",
                "updated_at"])
            touched_notifications[row.notification_id] = (
                row.notification)
    for notification in touched_notifications.values():
        statuses = list(notification.push_tickets.values_list(
            "status", flat=True))
        if statuses and all(
                s == PushTicket.Status.OK for s in statuses):
            _set_push_status(notification, "delivered")
        elif statuses and all(
                s == PushTicket.Status.ERROR for s in statuses):
            _set_push_status(notification, "failed")
    return counts
