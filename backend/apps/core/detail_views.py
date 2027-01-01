"""Family + Shelter detail landings (Kamal, Dec 28 2026).

One privacy-gated payload per landing. The server decides what a
viewer may see; the app never receives a wider payload and hides
fields in the UI.

Family visibility:
- self: everything, edit.
- organizer (supervisor/coordinator of the family's program):
  members/numbers, details, shelters, auto-scheduling, history,
  invites. Edit flags are granular: setup-access organizers
  (supervisors) edit members/details/auto/invites and use the
  merge/remove/delete overflow; shelter coordinators edit shelter
  mappings. Notifications/privacy are own-family only and are
  absent for organizers.
- other signed-in volunteer in the same program: read-only public
  view -- name, bubble, adult member names (a member who turned on
  hide-number or do-not-tag is omitted), mapped shelters, history
  totals, past Signups + consented pics, upcoming hosting. Never
  phone, home address, payment handles, ZIP, pending invites, or
  minors: those keys are absent, not nulled.

Shelter visibility:
- signed-in program members: name/city/meals/status/next service,
  address + notes, upcoming/past Signups, consented pics, rotation
  families (name + bubble only), menus, own join/leave state.
- contact name/phone: Signup team for this shelter (accepted or
  completed offer here, grouped shelters included) + organizers
  of this shelter only. Absent otherwise.
- organizer issue lines only for organizers of this shelter.
  No asks to serve anywhere (deleted Dec 28 2026).
"""
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.core.utils import (
    adult_avatar_url,
    display_name,
    family_avatar_url,
    normalize_phone,
    photo_public_url,
)
from apps.families.models import Consent, Family
from apps.programs.models import ProgramMembership
from apps.programs.permissions import (
    can_access_program,
    can_coordinate_program,
    can_coordinate_shelter,
    can_manage_program,
)
from apps.shelters.models import Shelter

ROLE_LABELS = {
    "cook": "Host", "contributor": "Contributor",
    "delivery": "Delivery", "cook_delivery": "Host and deliver",
}


def _shelter_ref(shelter):
    if shelter is None:
        return None
    return {
        "id": str(shelter.id), "name": shelter.name,
        "city": shelter.city or "", "area": shelter.area or "",
        "meals_needed": shelter.meals_needed,
        "is_active": shelter.is_active,
    }


def _family_ref(family):
    return {
        "id": str(family.id), "name": display_name(family.name),
        "avatar_url": family_avatar_url(family),
    }


def _row_action_fields(shift, *, is_host, is_organizer,
                       show_attribution):
    """History-row chip/action fields (Kamal, Dec 31 2026).

    Attribution (auto/host/organizer labels) only for own family,
    organizers and the Signup team; another family's public
    history and shelter past service get the plain lifecycle chip
    so a host is not publicly labelled as not having confirmed.
    next_action is server-decided with endpoint permissions.
    """
    from apps.shifts.services import history_next_action

    stage = shift.lifecycle_stage
    consented = shift.consented_photo_count
    return {
        "completion_label": (shift.completion_label
                             if show_attribution else None),
        "cancellation_label": (shift.cancellation_label
                               if show_attribution else None),
        "cancel_reason": shift.cancel_reason or "",
        "cancel_reason_label": (
            shift.CancelReason(shift.cancel_reason).label
            if shift.cancel_reason else ""),
        "thank_you_no_pics": bool(
            stage == "ready_for_post" and not consented),
        "consented_photo_count": consented,
        "next_action": history_next_action(
            shift, is_host=is_host, is_organizer=is_organizer),
    }


def _signup_row(offer, *, viewer="volunteer"):
    shift = offer.shift
    primary_id = shift.primary_shift_id or shift.id
    privileged = viewer in ("self", "organizer")
    row = {
        "offer_id": str(offer.id),
        "shift_id": str(primary_id),
        "date": shift.date.isoformat(),
        "start_time": (shift.start_time.isoformat()
                       if shift.start_time else None),
        "shelter": _shelter_ref(shift.shelter),
        "role": offer.role,
        "role_label": ROLE_LABELS.get(offer.role, offer.role),
        "status": offer.status,
        "meals_needed": shift.meals_needed,
        "lifecycle_stage": shift.lifecycle_stage,
        "lifecycle_label": shift.lifecycle_label,
    }
    row.update(_row_action_fields(
        shift,
        is_host=bool(viewer == "self"
                     and offer.role in ("cook", "cook_delivery")),
        is_organizer=viewer == "organizer",
        show_attribution=privileged))
    return row


def _consented_photos(shift_ids, limit=24):
    if not shift_ids:
        return []
    from apps.shifts.models import Photo

    photos = (Photo.objects.filter(
        shift_id__in=shift_ids, consent_confirmed=True)
        .select_related("shift").order_by("-created_at")[:limit])
    out = []
    for photo in photos:
        url = photo_public_url(photo)
        if url:
            out.append({
                "id": str(photo.id), "url": url,
                "caption": photo.caption or "",
                "shift_id": str(photo.shift_id) if photo.shift_id else None,
                "date": (photo.shift.date.isoformat()
                         if photo.shift_id else None),
            })
    return out


class FamilyDetailView(APIView):
    """GET/PATCH families/<family_id>/detail/?program=<slug>."""

    permission_classes = [IsAuthenticated]

    def _resolve(self, request, family_id):
        family = get_object_or_404(
            Family.objects.prefetch_related(
                "members__user", "members__consents"),
            pk=family_id)
        slug = (request.query_params.get("program")
                or (request.data.get("program_slug")
                    if isinstance(request.data, dict) else None))
        memberships = list(
            family.program_memberships.select_related("program")
            .order_by("created_at"))
        membership = None
        if slug:
            membership = next(
                (m for m in memberships if m.program.slug == slug), None)
            if membership is None:
                raise Http404("Family not found.")
        else:
            membership = next(
                (m for m in memberships
                 if m.status == ProgramMembership.Status.ACTIVE),
                memberships[0] if memberships else None)
        program = membership.program if membership else None
        own = get_user_family(request.user)
        is_self = bool(own and own.id == family.id)
        is_organizer = bool(
            program and can_coordinate_program(request.user, program))
        can_manage = bool(
            program and can_manage_program(request.user, program))
        if not is_self and not is_organizer:
            # Other volunteers: same active program only, else the
            # family is invisible (404, not 403).
            if (program is None or membership is None
                    or membership.status
                    != ProgramMembership.Status.ACTIVE
                    or not can_access_program(request.user, program)):
                raise Http404("Family not found.")
        viewer = ("self" if is_self
                  else "organizer" if is_organizer else "volunteer")
        return family, program, membership, viewer, can_manage

    def get(self, request, family_id):
        family, program, membership, viewer, can_manage = self._resolve(
            request, family_id)
        return Response(self._payload(
            request, family, program, membership, viewer, can_manage))

    def patch(self, request, family_id):
        """Edit family details: self, or setup-access organizer.

        Name/address/ZIP/payment handles only. Privacy,
        notifications and phone changes are never editable here:
        they belong to the person themselves.
        """
        family, program, membership, viewer, can_manage = self._resolve(
            request, family_id)
        if viewer != "self" and not can_manage:
            return Response(
                {"detail": "Only this family or an organizer with "
                           "setup access can edit these details."},
                status=403)
        allowed = {"name", "home_address", "home_zip", "zelle_handle",
                   "venmo_handle", "paypal_handle",
                   "payment_display_name", "program_slug"}
        unknown = set(request.data) - allowed
        if unknown:
            return Response(
                {"detail": "Fields not editable here: "
                           f"{sorted(unknown)}. Privacy, notifications "
                           "and phone numbers belong to the person "
                           "themselves.",
                 "code": "unknown_fields"}, status=400)
        if "name" in request.data:
            from apps.core.utils import is_placeholder_family_name

            name = str(request.data["name"] or "").strip()
            if is_placeholder_family_name(name):
                return Response(
                    {"detail": "Enter the family's real name."},
                    status=400)
            family.name = name[:160]
        if "home_address" in request.data:
            family.home_address = str(
                request.data["home_address"] or "").strip()[:255]
        if "home_zip" in request.data:
            digits = "".join(
                c for c in str(request.data["home_zip"] or "")
                if c.isdigit())
            if digits and len(digits) != 5:
                return Response(
                    {"detail": "Enter a 5-digit ZIP code."}, status=400)
            family.home_zip = digits
        for field in ("zelle_handle", "venmo_handle", "paypal_handle",
                      "payment_display_name"):
            if field in request.data:
                setattr(family, field, " ".join(
                    str(request.data[field] or "").split())[:160])
        family.save()
        return Response(self._payload(
            request, family, program, membership, viewer, can_manage))

    def _payload(self, request, family, program, membership, viewer,
                 can_manage):
        from apps.shifts.models import ServiceRecord, ShiftOffer

        privileged = viewer in ("self", "organizer")
        today = timezone.localdate()
        members = list(family.members.all())
        consents_by_member = {
            m.id: {c.kind: c.granted for c in m.consents.all()}
            for m in members}

        if privileged:
            member_rows = [{
                "id": str(m.id), "name": m.name,
                "relationship": m.relationship, "phone": m.phone,
                "phone_verified": m.phone_verified,
                "is_primary": m.is_primary, "is_minor": m.is_minor,
                "is_minor_override": m.is_minor_override,
                "has_login": m.user_id is not None,
                "avatar_url": (None if m.is_minor
                               else adult_avatar_url(m.user)),
            } for m in members]
        else:
            # Public: adults only, and a member who opted to hide
            # their number or not be tagged is not named at all.
            member_rows = []
            for m in members:
                if m.is_minor:
                    continue
                opted_out = consents_by_member.get(m.id, {})
                if (opted_out.get(Consent.Kind.HIDE_PHONE)
                        or opted_out.get(Consent.Kind.NO_TAGGING)):
                    continue
                name = display_name(m.name, "")
                if not name:
                    continue
                member_rows.append({
                    "name": name, "is_primary": m.is_primary,
                    "avatar_url": adult_avatar_url(m.user),
                })

        mappings = []
        if program is not None:
            qs = (family.shelter_mappings
                  .filter(shelter__program=program)
                  .select_related("shelter").order_by("shelter__name"))
            for mapping in qs:
                if not privileged and not mapping.is_active:
                    continue
                mappings.append({
                    "id": str(mapping.id),
                    "shelter": _shelter_ref(mapping.shelter),
                    "joined": mapping.is_active,
                    "eligible": mapping.eligible,
                    "source": mapping.source,
                })

        offers = []
        if program is not None:
            offers = list(
                ShiftOffer.objects.filter(
                    family=family, shift__shelter__program=program)
                .select_related("shift", "shift__shelter",
                                "shift__primary_shift")
                .prefetch_related("shift__photos",
                                  "shift__primary_shift__photos",
                                  "shift__offers",
                                  "shift__primary_shift__offers")
                .order_by("-shift__date", "-offered_at"))
        accepted = [o for o in offers
                    if o.status in ("accepted", "completed")]
        upcoming = [o for o in accepted if o.shift.date >= today]
        past = [o for o in accepted if o.shift.date < today]
        if not privileged:
            # Public upcoming is hosting only.
            upcoming = [o for o in upcoming
                        if o.role in ("cook", "cook_delivery")]
        records = []
        if program is not None:
            records = list(
                ServiceRecord.objects.filter(
                    family=family, shelter__program=program)
                .select_related("shelter").order_by("-service_date"))
        meals = sum(r.meals_served for r in records)
        record_rows = [{
            "id": str(r.id), "date": r.service_date.isoformat(),
            "shelter": _shelter_ref(r.shelter),
            "shift_id": str(r.shift_id) if r.shift_id else None,
            "meals_served": r.meals_served, "kind": r.kind,
        } for r in records if not r.shift_id]
        photo_shift_ids = {
            (o.shift.primary_shift_id or o.shift_id) for o in past}
        since = None
        if membership is not None:
            since = membership.created_at.date().isoformat()
        elif family.created_at:
            since = family.created_at.date().isoformat()

        payload = {
            "family_id": str(family.id),
            "name": display_name(family.name),
            "avatar_url": family_avatar_url(family),
            "viewer": viewer,
            "program": ({
                "id": str(program.id), "slug": program.slug,
                "name": program.name,
                "brand_name": getattr(program, "brand_name", "") or "",
            } if program else None),
            "membership_status": (membership.status
                                  if membership else None),
            "is_active": family.is_active,
            # Test-family flag (#245): only self/organizer payloads
            # carry it; browsing volunteers never learn it here.
            "is_test_family": bool(family.is_demo) if privileged
            else False,
            "since": since,
            "stats": {
                "signups": len(past) + len(record_rows),
                "upcoming": len(upcoming),
                "meals_credited": meals,
                "services": len(records),
            },
            "members": member_rows,
            "shelters": mappings,
            "history": {
                "upcoming": [_signup_row(o, viewer=viewer)
                             for o in upcoming],
                "past": [_signup_row(o, viewer=viewer)
                         for o in past],
                "service_records": record_rows,
                "photos": _consented_photos(photo_shift_ids),
                "totals": {
                    "upcoming": len(upcoming), "past": len(past),
                    "meals_credited": meals,
                    "services": len(records),
                },
            },
            "permissions": {
                "can_edit_members": bool(
                    viewer == "self" or can_manage),
                "can_edit_details": bool(
                    viewer == "self" or can_manage),
                "can_edit_shelters": bool(privileged),
                "can_edit_auto": bool(viewer == "self" or can_manage),
                "can_edit_invites": bool(
                    viewer == "self" or can_manage),
                "can_merge_remove_delete": bool(can_manage),
                "can_flip_test_flag": bool(can_manage),
                "can_view_notifications_privacy": viewer == "self",
            },
        }
        if privileged:
            payload["details"] = {
                "name": family.name,
                "home_address": family.home_address or "",
                "home_zip": family.home_zip or "",
                "zelle_handle": family.zelle_handle or "",
                "venmo_handle": family.venmo_handle or "",
                "paypal_handle": family.paypal_handle or "",
                "payment_display_name":
                    family.payment_display_name or "",
            }
            from apps.shifts.services import auto_scheduling_payload

            auto = (auto_scheduling_payload(program, family)
                    if program is not None else None)
            pending = [o for o in offers if o.status == "offered"]
            if auto is not None:
                auto = dict(auto)
                auto["pending_invites"] = len(pending)
            payload["auto_scheduling"] = auto
            invite_rows = []
            for offer in offers:
                if offer.status == "accepted":
                    continue
                row = _signup_row(offer, viewer=viewer)
                row.update({
                    "source": offer.source,
                    "reminders_sent": offer.reminders_sent,
                    "expires_at": (offer.expires_at.isoformat()
                                   if offer.expires_at else None),
                    "offered_at": (offer.offered_at.isoformat()
                                   if offer.offered_at else None),
                })
                invite_rows.append(row)
            family_invites = []
            for invite in family.invites.order_by("-created_at")[:20]:
                if invite.redeemed_at or invite.revoked_at:
                    continue
                family_invites.append({
                    "id": str(invite.id),
                    "invited_name": invite.invited_name or "",
                    "expires_at": invite.expires_at.isoformat(),
                    "expired": invite.expires_at < timezone.now(),
                })
            from apps.shifts.services import (
                family_invite_history_rows,
            )

            payload["invites"] = {
                "signups": invite_rows,
                "family_invites": family_invites,
                "pending_count": len(pending),
                # Organizer / own family only (privileged gate
                # above); other volunteers get no invites key.
                "history": family_invite_history_rows(
                    family, program=program),
            }
        if viewer == "self":
            own_member = next(
                (m for m in members
                 if m.user_id == request.user.id
                 or (m.phone and request.user.phone
                     and normalize_phone(m.phone)
                     == normalize_phone(request.user.phone))),
                None)
            whatsapp_enabled = None
            if program is not None:
                from apps.communications.optin import (
                    whatsapp_messages_enabled,
                )

                whatsapp_enabled = whatsapp_messages_enabled(
                    program, family)
            from apps.communications.models import (
                AppNotificationPreference,
            )

            pref = AppNotificationPreference.objects.filter(
                user=request.user).first()
            payload["notifications_privacy"] = {
                "member_id": (str(own_member.id)
                              if own_member else None),
                "consents": (consents_by_member.get(own_member.id, {})
                             if own_member else {}),
                "whatsapp_enabled": whatsapp_enabled,
                "push_enabled": pref.push_enabled if pref else True,
            }
        return payload


class ShelterDetailView(APIView):
    """GET shelters/<shelter_id>/detail/ -- landing payload."""

    permission_classes = [IsAuthenticated]

    def get(self, request, shelter_id):
        shelter = get_object_or_404(
            Shelter.objects.select_related("program"), pk=shelter_id)
        program = shelter.program
        if not can_access_program(request.user, program):
            raise Http404("Shelter not found.")
        from apps.shifts.models import Shift, ShiftOffer

        today = timezone.localdate()
        from apps.core.test_families import hide_signup_from_lists, show_test_data

        show_test = show_test_data(request)
        is_organizer = can_coordinate_shelter(request.user, shelter)
        can_edit = can_manage_program(request.user, program)
        own_family = get_user_family(request.user)

        shifts = list(
            Shift.objects.filter(shelter=shelter)
            .select_related("shelter")
            .prefetch_related("offers__family", "linked_shifts__shelter",
                              "photos", "primary_shift__photos",
                              "primary_shift__offers")
            .order_by("date"))
        # Grouped Signups where this shelter is linked: the Signup
        # lives on the primary, but it is still this shelter's
        # service and its team may see the contact here.
        linked = list(
            Shift.objects.filter(linked_shifts__shelter=shelter)
            .select_related("shelter")
            .prefetch_related("offers__family", "linked_shifts__shelter",
                              "photos", "primary_shift__photos",
                              "primary_shift__offers")
            .distinct().order_by("date"))
        all_shifts = {s.id: s for s in shifts + linked}
        upcoming_shifts = [s for s in all_shifts.values()
                           if s.date >= today
                           and s.status != Shift.Status.CANCELLED]
        past_shifts = [s for s in all_shifts.values()
                       if s.date < today]
        upcoming_shifts.sort(key=lambda s: s.date)
        past_shifts.sort(key=lambda s: s.date, reverse=True)

        def signup_row(shift):
            primary_id = shift.primary_shift_id or shift.id
            host = delivery = None
            contributors = 0
            for offer in shift.offers.all():
                if offer.status not in ("accepted", "completed"):
                    continue
                if offer.role in ("cook", "cook_delivery") and not host:
                    host = offer.family
                if offer.role in ("delivery", "cook_delivery") \
                        and not delivery:
                    delivery = offer.family
                if offer.role == "contributor" and (
                        show_test or not offer.family.is_demo
                        or (own_family
                            and offer.family_id == own_family.id)):
                    contributors += 1
            needs = []
            if shift.date >= today and shift.status != "cancelled":
                if not host:
                    needs.append("host")
                if not delivery:
                    needs.append("delivery")
            row = {
                "shift_id": str(primary_id),
                "date": shift.date.isoformat(),
                "start_time": (shift.start_time.isoformat()
                               if shift.start_time else None),
                "shelter": _shelter_ref(shelter),
                "meals_needed": shift.meals_needed,
                "status": shift.status,
                "lifecycle_stage": shift.lifecycle_stage,
                "lifecycle_label": shift.lifecycle_label,
                "host_family": (
                    {"id": None, "name": "Host taken",
                     "avatar_url": None}
                    if host is not None and host.is_demo
                    and not show_test
                    and not (own_family and host.id == own_family.id)
                    else _family_ref(host) if host else None),
                "delivery_family": (
                    {"id": None, "name": "Delivery taken",
                     "avatar_url": None}
                    if delivery is not None and delivery.is_demo
                    and not show_test
                    and not (own_family
                             and delivery.id == own_family.id)
                    else _family_ref(delivery) if delivery else None),
                "host_is_test_family": bool(
                    show_test and host is not None and host.is_demo),
                "contributor_count": contributors,
                "needs": needs,
                "cancel_reason": shift.cancel_reason or "",
            }
            is_host = bool(own_family and host
                           and own_family.id == host.id)
            on_team = bool(own_family) and any(
                offer.family_id == own_family.id
                and offer.status in ("accepted", "completed")
                for offer in shift.offers.all())
            row.update(_row_action_fields(
                shift, is_host=is_host, is_organizer=is_organizer,
                show_attribution=bool(is_organizer or on_team)))
            return row

        upcoming_rows = [signup_row(s) for s in upcoming_shifts]
        past_shifts = [s for s in past_shifts
                       if not hide_signup_from_lists(
                           s, request, today=today)]
        past_rows = [signup_row(s) for s in past_shifts]
        next_row = upcoming_rows[0] if upcoming_rows else None

        # Contact: this shelter's Signup team + its organizers.
        is_team = False
        if own_family is not None and all_shifts:
            is_team = ShiftOffer.objects.filter(
                family=own_family,
                shift_id__in=list(all_shifts),
                status__in=("accepted", "completed")).exists()

        rotation = []
        rotation_qs = shelter.volunteer_mappings.filter(is_active=True)
        if not show_test:
            rotation_qs = rotation_qs.exclude(
                family__is_demo=True)
            if own_family is not None:
                from django.db.models import Q

                rotation_qs = shelter.volunteer_mappings.filter(
                    is_active=True).filter(
                    Q(family__is_demo=False)
                    | Q(family_id=own_family.id))
        for mapping in (rotation_qs
                        .select_related("family")
                        .prefetch_related("family__members__user")
                        .order_by("family__name")):
            row = _family_ref(mapping.family)
            row.update({
                "mapping_id": str(mapping.id),
                "eligible": mapping.eligible,
                "is_own_family": bool(
                    own_family and own_family.id == mapping.family_id),
            })
            if is_organizer:
                member = (mapping.family.members
                          .filter(is_primary=True).exclude(phone="")
                          .first()
                          or mapping.family.members.exclude(phone="")
                          .first())
                row["primary_phone"] = member.phone if member else ""
            rotation.append(row)

        joined = False
        if own_family is not None:
            joined = shelter.volunteer_mappings.filter(
                family=own_family, is_active=True).exists()

        menus = []
        for selection in (shelter.menu_selections
                          .filter(is_active=True)
                          .select_related("menu_item")
                          .order_by("sort_order", "menu_item__name")):
            item = selection.menu_item
            menus.append({
                "id": str(selection.id),
                "menu_item_id": str(item.id),
                "name": item.name, "category": item.category,
                "description": item.description or "",
                "serves": selection.serves_override or item.serves,
                "notes": selection.notes or "",
            })

        issues = []
        status_label = "On track"
        if not shelter.is_active:
            status_label = "Closed"
            if is_organizer:
                issues.append({
                    "key": "closed", "label": "Closed — tap to reopen",
                    "section": "closure"})
        else:
            if is_organizer:
                if not (shelter.address or "").strip():
                    issues.append({
                        "key": "address",
                        "label": "Address missing — add address",
                        "section": "edit"})
                if shelter.latitude is None or shelter.longitude is None:
                    issues.append({
                        "key": "coordinates",
                        "label": "Add coordinates to auto-map nearby "
                                 "families",
                        "section": "edit"})
                if not upcoming_rows:
                    issues.append({
                        "key": "no-signups",
                        "label": "No upcoming Signups published — "
                                 "add or generate Signups",
                        "section": "signups"})
                unfilled = [r for r in upcoming_rows if r["needs"]]
                if unfilled:
                    issues.append({
                        "key": "unfilled",
                        "label": f"{len(unfilled)} upcoming "
                                 f"{'Signup' if len(unfilled) == 1 else 'Signups'} "
                                 "still need a family",
                        "section": "signups",
                        "shift_id": unfilled[0]["shift_id"]})
                waiting = [r for r in past_rows
                           if r["lifecycle_stage"] == "waiting_for_pics"]
                if waiting:
                    issues.append({
                        "key": "pics",
                        "label": f"{len(waiting)} past "
                                 f"{'Signup' if len(waiting) == 1 else 'Signups'} "
                                 "waiting for pics / details",
                        "section": "history",
                        "shift_id": waiting[0]["shift_id"]})
            if issues:
                status_label = "Needs attention"

        past_ids = {(s.primary_shift_id or s.id) for s in past_shifts}
        photos = _consented_photos(past_ids)
        # Thank-you state rides the lifecycle label on each
        # past row; no thank-you feature is built here.

        payload = {
            "shelter_id": str(shelter.id),
            "name": shelter.name,
            "city": shelter.city or "", "area": shelter.area or "",
            "meals_needed": shelter.meals_needed,
            "is_active": shelter.is_active,
            "status_label": status_label,
            "program": {
                "id": str(program.id), "slug": program.slug,
                "name": program.name,
                "brand_name": getattr(program, "brand_name", "") or "",
            },
            "next_service": next_row,
            "address": shelter.address or "",
            "notes": shelter.notes or "",
            "address_missing": bool(
                shelter.is_active
                and not (shelter.address or "").strip()),
            "coordinates_missing": bool(
                shelter.is_active
                and (shelter.latitude is None
                     or shelter.longitude is None)),
            "upcoming": upcoming_rows,
            "past": past_rows,
            "photos": photos,
            "rotation": rotation,
            "menus": menus,
            "joined": joined,
            "viewer": ("organizer" if is_organizer
                       else "team" if is_team else "volunteer"),
            "permissions": {
                "can_edit": bool(can_edit),
                "can_manage_signups": bool(is_organizer),
                "can_manage_rotation": bool(is_organizer),
                "can_manage_menus": bool(is_organizer),
                "can_close_reopen": bool(is_organizer),
                "can_join_leave": bool(own_family is not None),
            },
        }
        if is_organizer:
            payload["issues"] = issues
        if is_organizer or is_team:
            payload["contact"] = {
                "name": shelter.contact_name or "",
                "phone": shelter.contact_phone or "",
            }
        return Response(payload)
