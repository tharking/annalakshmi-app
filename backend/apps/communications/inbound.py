"""WhatsApp quick-reply button payload routing.

Payload format (providers.button_payload):
annalakshmi:v1:<kind>:<action>:<reference_id>

Every action re-checks that the sender's phone belongs to the family
the reference belongs to; a forwarded/guessed payload from another
number does nothing. Bare keyword replies stay in optin.py.
"""
import uuid

from apps.core.utils import normalize_phone


def _family_for_phone(phone):
    from apps.families.models import FamilyMember

    member = FamilyMember.objects.filter(
        phone=normalize_phone(phone or "")).select_related("family").first()
    return member.family if member else None


def handle_button_payload(phone, payload, program=None):
    result = _handle_button_payload(phone, payload, program=program)
    outcome = result.get("action", "")
    if outcome and not outcome.startswith("ignored"):
        # Cross-channel dedupe: the inbox copy of this message is
        # resolved too, so its buttons become "already done".
        from .app_notifications import mark_payload_actioned

        mark_payload_actioned(phone, payload, channel="whatsapp",
                              result=outcome)
    return result


def _handle_button_payload(phone, payload, program=None):
    parts = (payload or "").split(":", 4)
    if len(parts) != 5 or parts[0] != "annalakshmi" or parts[1] != "v1":
        return {"action": "ignored", "programs": []}
    _, _, kind, action, reference_id = parts
    try:
        reference_id = uuid.UUID(reference_id)
    except (ValueError, AttributeError):
        return {"action": "ignored", "programs": []}
    family = _family_for_phone(phone)
    if family is None:
        return {"action": "ignored_unknown_phone", "programs": []}

    from .optin import handle_inbound_keyword

    if kind == "intro" and str(family.id) == str(reference_id):
        keyword = {"yes": "YES", "manual": "MANUAL",
                   "leave": "LEAVE"}.get(action)
        if keyword:
            return handle_inbound_keyword(phone, keyword, program=program)
    if kind == "family_invite":
        from apps.families.models import FamilyMember

        member = FamilyMember.objects.filter(
            pk=reference_id, family=family,
            phone=normalize_phone(phone or "")).first()
        if member is None:
            return {"action": "ignored", "programs": []}
        if action == "confirm":
            member.phone_verified = True
            member.save(update_fields=["phone_verified", "updated_at"])
            return {"action": "family_invite_confirmed", "programs": []}
        if action == "stop":
            return handle_inbound_keyword(phone, "STOP", program=program)
    if kind == "family_join":
        # "X asked to join your family": only an adult member of the
        # target family, tapping from their own number, can decide.
        # The requester (or a forwarded payload) does nothing.
        from apps.families.join_requests import (
            JoinRequestError,
            decide_join_request,
        )
        from apps.families.models import FamilyJoinRequest, FamilyMember

        join_request = FamilyJoinRequest.objects.filter(
            pk=reference_id, target_family=family).first()
        member = FamilyMember.objects.filter(
            family=family, phone=normalize_phone(phone or "")).first()
        if join_request is None or member is None or member.is_minor:
            return {"action": "ignored", "programs": []}
        if action not in ("approve", "decline"):
            return {"action": "ignored", "programs": []}
        try:
            decide_join_request(
                join_request, member, approve=action == "approve",
                via=FamilyJoinRequest.DecidedVia.WHATSAPP)
        except JoinRequestError as exc:
            return {"action": f"family_join_{exc.code}",
                    "programs": []}
        return {"action": f"family_join_{action}d", "programs": []}
    if kind in ("offer", "signup_invite", "reminder_1month",
                "reminder_1week"):
        from apps.shifts import services
        from apps.shifts.models import ShiftOffer

        offer = ShiftOffer.objects.filter(
            pk=reference_id, family=family).select_related(
            "shift", "shift__shelter__program").first()
        if offer is None:
            return {"action": "ignored", "programs": []}
        slug = offer.shift.shelter.program.slug
        if kind in ("offer", "signup_invite") and action == "accept" and \
                offer.status == ShiftOffer.Status.OFFERED:
            try:
                services.accept_offer(offer)
            except ValueError as exc:
                # Distinct replies (issue #142): a past Signup or a
                # filled role is not a blocked number, and the
                # family is told why instead of hearing nothing.
                code = getattr(exc, "code", "")
                if code == "number_blocked":
                    return {"action": "number_blocked",
                            "programs": [slug]}
                action = {"signup_passed": "offer_signup_passed",
                          "role_filled": "offer_role_filled",
                          "offer_not_open": "offer_not_open"}.get(code)
                if action:
                    services.notify_family(
                        family, f"Thank you for replying. {exc}",
                        program=offer.shift.shelter.program,
                        reference_id=offer.id, shift=offer.shift)
                    return {"action": action, "programs": [slug]}
                return {"action": "offer_accept_failed",
                        "programs": [slug]}
            return {"action": "offer_accepted", "programs": [slug]}
        if kind in ("offer", "signup_invite") and \
                action in ("decline", "skip") and \
                offer.status == ShiftOffer.Status.OFFERED:
            services.decline_offer(
                offer, "skip" if action == "skip"
                else "Declined on WhatsApp")
            return {"action": "offer_declined", "programs": [slug]}
        if kind == "signup_invite" and action == "other_date" and \
                offer.status == ShiftOffer.Status.OFFERED:
            # Not terminal: family picks an alternate date in the
            # app/Home invite card (instant signup there).
            services.notify_organizers(
                offer.shift.shelter.program,
                f"{family.name} asked for another date instead of "
                f"{offer.shift.shelter.name} on "
                f"{offer.shift.date:%b %d}. Their invite is still "
                "open.",
                shelters=[offer.shift.shelter],
                reference_type="shift_offer", reference_id=offer.id,
                dedupe_prefix=f"invite_other_date:{offer.id}")
            return {"action": "offer_other_date", "programs": [slug]}
        if action == "confirm" and \
                offer.status == ShiftOffer.Status.ACCEPTED:
            return {"action": "reminder_confirmed", "programs": [slug]}
        if action == "substitute" and \
                offer.status == ShiftOffer.Status.ACCEPTED:
            req = services.request_replacement(
                offer, note="Substitute requested on WhatsApp")
            services.notify_organizers(
                offer.shift.shelter.program,
                f"{family.name} needs a substitute for "
                f"{offer.shift.shelter.name} on "
                f"{offer.shift.date:%b %d}.",
                shelters=[offer.shift.shelter],
                reference_type="replacement_request",
                reference_id=req.id,
                dedupe_prefix=f"substitute_requested:{req.id}")
            return {"action": "substitute_requested", "programs": [slug]}
        return {"action": "ignored_stale", "programs": [slug]}
    if kind == "replacement":
        from apps.shifts import services
        from apps.shifts.models import ReplacementRequest

        req = ReplacementRequest.objects.filter(
            pk=reference_id).select_related(
            "shift__shelter__program", "requested_by_family").first()
        if req is None or req.requested_by_family_id == family.id:
            return {"action": "ignored", "programs": []}
        slug = req.shift.shelter.program.slug
        if action == "cover" and \
                req.status == ReplacementRequest.Status.OPEN:
            from apps.programs.access import family_blocked

            if family_blocked(req.shift.shelter.program, family):
                return {"action": "number_blocked", "programs": [slug]}
            req.claimed_by_family = family
            from django.utils import timezone

            req.claimed_at = timezone.now()
            req.status = ReplacementRequest.Status.CLAIMED
            req.save(update_fields=["claimed_by_family", "claimed_at",
                                    "status", "updated_at"])
            services.notify_family(
                req.requested_by_family,
                f"{family.name} offered to take your "
                f"{req.shift.shelter.name} shift on "
                f"{req.shift.date:%b %d}. Please confirm in the app.",
                program=req.shift.shelter.program, reference_id=req.id,
                shift=req.shift)
            return {"action": "replacement_claimed", "programs": [slug]}
        if action == "decline":
            return {"action": "replacement_declined", "programs": [slug]}
    return {"action": "ignored", "programs": []}
