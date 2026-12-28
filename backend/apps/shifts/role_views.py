"""Coordinator assignment + volunteer application/replacement endpoints.

Permission shape (program-first):
- Assign/unassign, add/delete shifts, approve applications: coordinator
  of THIS shelter, program supervisor, or global admin. Coordinator of
  another shelter in the same program: 403. Other program: 404.
- Apply/claim: volunteer family that is an active member of the
  shift's program. Applying to an open slot instant-confirms
  (issue #87); blocked numbers are refused before that.
- Replacement confirm: original family or coordinator/supervisor.
"""
import math
from datetime import date as date_cls

from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.families.models import Family
from apps.programs.models import ProgramMembership
from apps.programs.permissions import (
    can_access_program,
    can_coordinate_shelter,
    user_program_ids,
)
from apps.shelters.role_views import require_coordinator, shelter_or_404

from . import services
from .models import (
    CookingParty,
    JoinRequest,
    MenuItem,
    ReplacementRequest,
    Shift,
    ShiftApplication,
    ShiftOffer,
)
from .serializers import (
    CookingPartySerializer,
    JoinRequestSerializer,
    MenuItemSerializer,
    ReplacementRequestSerializer,
    ShiftApplicationSerializer,
    ShiftSerializer,
)


def shift_or_404(request, shift_id):
    shift = get_object_or_404(
        Shift.objects.select_related("shelter", "shelter__program"),
        pk=shift_id)
    if not can_access_program(request.user, shift.shelter.program):
        raise Http404("Shift not found.")
    return shift


def _member_family(request, program):
    family = get_user_family(request.user)
    if family is None:
        return None, Response({"detail": "Register your family first."},
                              status=400)
    if not ProgramMembership.objects.filter(
            program=program, family=family,
            status=ProgramMembership.Status.ACTIVE).exists():
        return None, Response(
            {"detail": "Your family is not a member of this program."},
            status=403)
    return family, None


def _program_family(family_id, program):
    return Family.objects.filter(
        pk=family_id, is_active=True,
        program_memberships__program=program,
        program_memberships__status=ProgramMembership.Status.ACTIVE,
    ).distinct().first()


class ShiftCreateView(APIView):
    """POST shifts/create/ {shelter_id, date, meals_needed?, ...}
    Add a single shift (coordinator of that shelter/supervisor)."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request):
        shelter = shelter_or_404(
            request, request.data.get("shelter_id") or request.data.get("shelter"))
        err = require_coordinator(request, shelter)
        if err:
            return err
        try:
            shift_date = date_cls.fromisoformat(str(request.data.get("date", "")))
        except ValueError:
            return Response({"detail": "date must be YYYY-MM-DD."}, status=400)
        if Shift.objects.filter(shelter=shelter, date=shift_date).exists():
            return Response(
                {"detail": "A shift already exists for this shelter/date."},
                status=409)
        shift = Shift.objects.create(
            shelter=shelter, date=shift_date,
            start_time=request.data.get("start_time") or None,
            meals_needed=int(request.data.get("meals_needed")
                             or shelter.meals_needed),
            notes=request.data.get("notes", ""))
        menu_ids = request.data.get("menu_item_ids") or []
        if menu_ids:
            # Explicit menu = in_app. No auto-default menu from the
            # shelter selection until the host chooses in_app.
            shift.menu_mode = "in_app"
            shift.save(update_fields=["menu_mode", "updated_at"])
            shift.menu_items.set(MenuItem.objects.filter(pk__in=menu_ids))
        from . import feed

        if menu_ids:
            feed.emit_menu(shift, actor=request.user,
                           before_names=[], before_mode="unset")
        return Response(ShiftSerializer(shift, context={"request": request}).data,
                        status=201)


class ShiftDetailView(APIView):
    """GET/DELETE shifts/{id}/ — detail for program members; delete is
    coordinator/supervisor with a confirmed-assignment guard."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="shifts_detail_retrieve")
    def get(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        data = ShiftSerializer(shift, context={"request": request}).data
        # Bundle preview for anyone deciding on this Signup:
        # organizer assigning, or a family accepting an offer /
        # asking for an open Signup. An already-assigned host does
        # not get the coordinator preview. Shelter name/meals/address/
        # notes only (signed-in visible per #73); never host address.
        from apps.core.permissions import get_user_family
        fam = get_user_family(request.user)
        deciding = bool(
            can_coordinate_shelter(request.user, shift.shelter)
            or not shift.offers.filter(status="accepted").exists()
            or (fam and shift.offers.filter(
                family=fam, status="offered").exists()))
        if deciding:
            data["nearby_group_preview"] = \
                services.nearby_group_preview(shift)
        if can_coordinate_shelter(request.user, shift.shelter):
            data["pending_applications"] = shift.applications.filter(
                status=ShiftApplication.Status.PENDING).count()
            data["open_replacements"] = shift.replacement_requests.filter(
                status__in=["open", "claimed"]).count()
            from .serializers import ShiftOfferSerializer
            data["offers"] = ShiftOfferSerializer(
                shift.offers.filter(status="offered")
                .select_related("family").order_by("offered_at"),
                many=True, context={"request": request}).data
            data["invites"] = services.invite_status_rows(shift)
        return Response(data)

    def delete(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        if shift.status == Shift.Status.COMPLETED:
            return Response({"detail": "A completed shift cannot be deleted."},
                            status=409)
        confirmed = shift.offers.filter(
            status=ShiftOffer.Status.ACCEPTED).exists()
        force = str(request.query_params.get("force", "")).lower() in (
            "true", "1", "yes") or bool(
            isinstance(request.data, dict) and request.data.get("force"))
        if confirmed and not force:
            return Response(
                {"detail": "This shift has confirmed assignments. "
                           "Re-send with force=true to cancel assignments, "
                           "party, delivery run and applications, and "
                           "notify the families."}, status=409)
        program = shift.shelter.program
        # Deleting one grouped shelter detaches it first: linked
        # shelters survive (promoted primary keeps host/party/run).
        services.detach_shift(shift)
        shift.refresh_from_db()
        notified = set()
        for offer in shift.offers.filter(status__in=["offered", "accepted"]):
            if offer.family_id not in notified:
                services.notify_family(
                    offer.family,
                    f"The {shift.shelter.name} shift on {shift.date:%b %d} "
                    f"has been cancelled. Thank you for being willing.",
                    program=program, reference_id=shift.id, shift=shift)
                notified.add(offer.family_id)
        for party in shift.parties.all():
            party.join_requests.filter(status__in=["pending", "accepted"]).update(
                status=JoinRequest.Status.CANCELLED)
            party.status = CookingParty.Status.CANCELLED
            party.shift = None
            party.save(update_fields=["status", "shift", "updated_at"])
        shift.delete()  # cascades offers/applications/runs/replacements
        return Response(status=204)


class ShiftInvitesView(APIView):
    """Organizer invite dashboard for one Signup (Phase 2).

    GET shifts/{id}/invites/ -> {invites: status rows for every
    invited family (pending/accepted+role/declined/cancelled/
    expired), suggestions: stale-first eligible families (terminal
    invites, blocked, ineligible, same-date accepted and team
    members excluded), pending_count, pending_target: 3,
    over_pending_target: bool}
    POST shifts/{id}/invites/ {family_ids: [...], role?} invites
    multiple families at once. Organizer may invite beyond 3
    pending; the response warns via over_pending_target.
    Coordinator of this shelter / supervisor only.
    """

    permission_classes = [IsAuthenticated]

    def _payload(self, shift):
        primary = services.primary_of(shift)
        pending = services.pending_invite_count(primary)

        def row(cand):
            fam = cand["family"]
            return {
                "family_id": str(fam.id),
                "family_name": fam.name,
                "days_since_last_signup":
                    cand["days_since_last_signup"],
                "never_served": cand["never_served"],
                "services_last_12m": cand["services_last_12m"],
                "last_served": (cand["last_served"].isoformat()
                                if cand["last_served"] else None),
                "auto_scheduling_on": cand["auto_on"],
            }

        suggestions = [row(c) for c in
                       services.invite_candidates(primary, auto=False)]
        # Next families auto-scheduling would invite (host still
        # open) once pending invites expire/decline: auto-eligible,
        # stale-first, same order the daily top-up uses.
        host_open = services.slot_family(primary, "cook") is None
        next_auto = ([row(c) for c in
                      services.invite_candidates(primary, auto=True)[:3]]
                     if host_open else [])
        return {
            "shift_id": str(primary.id),
            "date": primary.date.isoformat(),
            "shelter_name": primary.shelter.name,
            "invites": services.invite_status_rows(primary),
            "suggestions": suggestions,
            "next_auto_candidates": next_auto,
            "pending_count": pending,
            "pending_target": services.AUTO_PENDING_TARGET,
            "over_pending_target":
                pending > services.AUTO_PENDING_TARGET,
        }

    def get(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        return Response(self._payload(shift))

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        primary = services.primary_of(shift)
        if primary.date < timezone.localdate():
            return Response(
                {"detail": "That Signup has passed, so families "
                           "can no longer be invited."}, status=409)
        family_ids = request.data.get("family_ids") or []
        if not isinstance(family_ids, list) or not family_ids:
            return Response(
                {"detail": "family_ids must be a non-empty list."},
                status=400)
        role = request.data.get("role") or ShiftOffer.Role.COOK_DELIVERY
        if role not in ShiftOffer.Role.values:
            return Response(
                {"detail": f"role must be one of "
                           f"{ShiftOffer.Role.values}."}, status=400)
        families, skipped = [], []
        for family_id in family_ids:
            family = _program_family(family_id, primary.shelter.program)
            if family is None:
                skipped.append({"family_id": str(family_id),
                                "reason": "membership_not_active"})
            else:
                families.append(family)
        created, invite_skipped = services.invite_families(
            primary, families, source=ShiftOffer.Source.ORGANIZER,
            invited_by=request.user, role=role,
            # Explicit organizer lookup/add may re-invite a family
            # whose earlier invite declined/expired; suggestions
            # and auto invites still never do.
            override_terminal=bool(
                request.data.get("override_terminal")))
        payload = self._payload(primary)
        payload["created"] = [str(o.id) for o in created]
        payload["created_count"] = len(created)
        payload["skipped"] = skipped + invite_skipped
        if payload["over_pending_target"]:
            payload["warning"] = (
                f"{payload['pending_count']} families now have a "
                f"pending invite for this Signup (auto target is "
                f"{services.AUTO_PENDING_TARGET}).")
        return Response(payload, status=201 if created else 200)


class ShiftInviteRemindView(APIView):
    """POST shifts/{id}/invites/remind/ — organizer reminder to
    every pending invite for this Signup (same-day guard in
    services.remind_pending_invites)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        primary = services.primary_of(shift)
        if primary.date < timezone.localdate():
            return Response(
                {"detail": "That Signup has passed, so pending "
                           "invites can no longer be reminded."},
                status=409)
        sent, skipped = services.remind_pending_invites(primary)
        payload = ShiftInvitesView()._payload(primary)
        payload["reminded_count"] = sent
        payload["reminder_skipped_count"] = skipped
        return Response(payload)


class ShiftAssignView(APIView):
    """POST shifts/{id}/assign/ {family_id, role, group_nearby?} and
    POST shifts/{id}/unassign/ {role} (coordinator/supervisor)."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]
    action = None  # assign | unassign

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        role = request.data.get("role") or ShiftOffer.Role.COOK_DELIVERY
        if role not in ShiftOffer.Role.values:
            return Response(
                {"detail": f"role must be one of {ShiftOffer.Role.values}."},
                status=400)
        if self.action == "assign" and shift.date < timezone.localdate():
            return Response(
                {"detail": "That Signup has passed, so it can no "
                           "longer be assigned."}, status=409)
        try:
            if self.action == "assign":
                family = _program_family(request.data.get("family_id"),
                                         shift.shelter.program)
                if family is None:
                    return Response(
                        {"detail": "family_id must be an active member "
                                   "family of this program."}, status=400)
                services.assign_family(
                    shift, family, role, actor=request.user,
                    group_nearby=services.parse_group_nearby(request.data))
            else:
                affected = services.unassign_slot(shift, role,
                                                  actor=request.user)
                if not affected:
                    return Response(
                        {"detail": "That slot is not assigned."}, status=409)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        shift.refresh_from_db()
        return Response(ShiftSerializer(shift, context={"request": request}).data)


class ShiftApplyView(APIView):
    """POST shifts/{id}/apply/ {role, message?} — volunteer signs up
    for an open slot and is confirmed immediately (issue #87, Kamal
    Dec 25 2026): confirmation WhatsApp + inbox at once, organizers
    alerted in-app, filled slot is a clear 409. Blocked numbers get
    403 and are never confirmed. GET lists applications
    (coordinator/supervisor)."""

    serializer_class = ShiftApplicationSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        qs = shift.applications.select_related("family", "shift__shelter")
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        rows = list(qs)
        from .fairness import fairness_for_families

        context = {"request": request, "fairness_by_family":
                   fairness_for_families([r.family for r in rows],
                                         shelter=shift.shelter)}
        return Response(ShiftApplicationSerializer(
            rows, many=True, context=context).data)

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        family, err = _member_family(request, shift.shelter.program)
        if err:
            return err
        from apps.programs.access import BLOCKED_CODE, BLOCKED_DETAIL, family_blocked

        if family_blocked(shift.shelter.program, family):
            return Response({"detail": BLOCKED_DETAIL,
                             "code": BLOCKED_CODE}, status=403)
        role = request.data.get("role") or ShiftOffer.Role.COOK_DELIVERY
        if role not in ShiftOffer.Role.values:
            return Response(
                {"detail": f"role must be one of {ShiftOffer.Role.values}."},
                status=400)
        if shift.date < timezone.localdate():
            return Response(
                {"detail": "That signup has passed, so you can no "
                           "longer ask for it."}, status=409)
        if shift.status in (Shift.Status.COMPLETED, Shift.Status.CANCELLED):
            return Response({"detail": "This shift is no longer open."},
                            status=409)
        if family.id in {f.id for f in services.team_families(shift)}:
            return Response({"detail": "Your family is already on this Signup team."},
                            status=409)
        if not services.slot_open(shift, role):
            return Response(
                {"detail": "That slot is already filled. Watch the "
                           "replacement list for openings."}, status=409)
        try:
            application = services.confirm_self_signup(
                shift, family, role, actor=request.user,
                message=request.data.get("message", ""))
        except ValueError as exc:
            # BlockedNumberError is a ValueError with the blocked
            # code; keep its 403 instead of a generic 409.
            if getattr(exc, "code", None) == BLOCKED_CODE:
                return Response({"detail": BLOCKED_DETAIL,
                                 "code": BLOCKED_CODE}, status=403)
            return Response({"detail": str(exc)}, status=409)
        return Response(ShiftApplicationSerializer(application).data,
                        status=201)


class MyApplicationsView(APIView):
    serializer_class = ShiftApplicationSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response([])
        qs = family.shift_applications.select_related("shift__shelter")
        rows = list(qs)
        from .fairness import fairness_for_families

        # Own fairness; prefers_this_shelter is per-Signup shelter
        # and recomputed by the serializer against each row's
        # shelter, so the bulk stats map is safe to reuse.
        context = {"request": request, "fairness_by_family":
                   fairness_for_families([family])}
        return Response(ShiftApplicationSerializer(
            rows, many=True, context=context).data)


class ApplicationActionView(APIView):
    """POST applications/{id}/approve|reject/ (coordinator/supervisor)."""

    serializer_class = ShiftApplicationSerializer
    permission_classes = [IsAuthenticated]
    action = None

    def post(self, request, application_id):
        application = get_object_or_404(
            ShiftApplication.objects.select_related(
                "shift__shelter__program", "family"), pk=application_id)
        shift = application.shift
        if not can_access_program(request.user, shift.shelter.program):
            raise Http404("Application not found.")
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        if application.status != ShiftApplication.Status.PENDING:
            return Response({"detail": "This application was already reviewed."},
                            status=409)
        application.reviewed_by = request.user
        application.reviewed_at = timezone.now()
        if self.action == "approve":
            if shift.date < timezone.localdate():
                return Response(
                    {"detail": "That Signup has passed, so this ask "
                               "can no longer be confirmed."},
                    status=409)
            if not services.slot_open(shift, application.role):
                return Response({"detail": "That slot is already filled."},
                                status=409)
            try:
                services.assign_family(
                    shift, application.family, application.role,
                    actor=request.user,
                    group_nearby=services.parse_group_nearby(request.data))
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=409)
            application.status = ShiftApplication.Status.APPROVED
            application.save()
            # Other pending applications for a now-filled slot close out.
            for other in shift.applications.filter(
                    status=ShiftApplication.Status.PENDING).exclude(
                    pk=application.pk):
                if not services.slot_open(shift, other.role):
                    other.status = ShiftApplication.Status.REJECTED
                    other.rejection_reason = "Slot filled by another family."
                    other.reviewed_by = request.user
                    other.reviewed_at = timezone.now()
                    other.save()
                    services.notify_family(
                        other.family,
                        f"Thank you for applying for {shift.shelter.name} "
                        f"on {shift.date:%b %d}; that slot is now filled.",
                        program=shift.shelter.program,
                        reference_id=other.id, shift=shift)
        else:
            application.status = ShiftApplication.Status.REJECTED
            application.rejection_reason = request.data.get("reason", "")
            application.save()
            services.notify_family(
                application.family,
                f"Thank you for applying for {shift.shelter.name} on "
                f"{shift.date:%b %d}; the coordinator could not place "
                f"your family this time.",
                program=shift.shelter.program,
                reference_id=application.id, shift=shift)
        return Response(ShiftApplicationSerializer(application).data)


class ApplicationWithdrawView(APIView):
    """POST applications/{id}/withdraw/ — own family withdraws a
    pending ask to serve. Approved Signups are not withdrawn here
    (find a substitute instead); withdrawing twice is idempotent."""

    serializer_class = ShiftApplicationSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, application_id):
        family = get_user_family(request.user)
        if family is None:
            return Response({"detail": "No family yet."}, status=404)
        application = get_object_or_404(
            ShiftApplication.objects.select_related("shift__shelter"),
            pk=application_id, family=family)
        if application.status == ShiftApplication.Status.WITHDRAWN:
            return Response(ShiftApplicationSerializer(application).data)
        if application.status == ShiftApplication.Status.APPROVED:
            return Response(
                {"detail": "This Signup is already confirmed for "
                           "your family. Use Find a substitute "
                           "instead of withdrawing.",
                 "code": "already_approved"}, status=409)
        if application.status != ShiftApplication.Status.PENDING:
            return Response(
                {"detail": "This ask is already closed.",
                 "code": "application_closed"}, status=409)
        application.status = ShiftApplication.Status.WITHDRAWN
        application.save(update_fields=["status", "updated_at"])
        services.notify_organizers(
            application.shift.shelter.program,
            f"{family.name} withdrew their ask to serve for "
            f"{application.shift.shelter.name} on "
            f"{application.shift.date:%b %d}.",
            actor=request.user,
            shelters=[application.shift.shelter],
            reference_type="shift_application",
            reference_id=application.id,
            dedupe_prefix=f"application_withdrawn:{application.id}")
        return Response(ShiftApplicationSerializer(application).data)


class ReplacementListView(APIView):
    """GET replacements/?program={slug}&status=open — open swap
    candidates in programs the caller belongs to."""

    serializer_class = ReplacementRequestSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = ReplacementRequest.objects.select_related(
            "shift__shelter__program", "requested_by_family",
            "claimed_by_family")
        ids = user_program_ids(request.user)
        if ids is not None:
            qs = qs.filter(shift__shelter__program_id__in=ids)
        if request.query_params.get("program"):
            qs = qs.filter(
                shift__shelter__program__slug=request.query_params["program"])
        qs = qs.filter(status=request.query_params.get("status", "open"))
        rows = list(qs)
        from .fairness import fairness_for_families

        claimed = [r.claimed_by_family for r in rows
                   if r.claimed_by_family_id]
        context = {"request": request, "fairness_by_family":
                   fairness_for_families(
                       claimed,
                       shelter={r.claimed_by_family_id: r.shift.shelter
                                for r in rows if r.claimed_by_family_id})}
        return Response(ReplacementRequestSerializer(
            rows, many=True, context=context).data)


class ReplacementActionView(APIView):
    """POST replacements/{id}/claim|confirm|decline-claim|cancel/."""

    serializer_class = ReplacementRequestSerializer
    permission_classes = [IsAuthenticated]
    action = None

    def _req(self, request, replacement_id):
        req = get_object_or_404(
            ReplacementRequest.objects.select_related(
                "shift__shelter__program", "requested_by_family",
                "claimed_by_family"), pk=replacement_id)
        if not can_access_program(request.user, req.shift.shelter.program):
            raise Http404("Replacement request not found.")
        return req

    def _is_original_or_coordinator(self, request, req):
        family = get_user_family(request.user)
        return bool((family and family.id == req.requested_by_family_id)
                    or can_coordinate_shelter(request.user, req.shift.shelter))

    def post(self, request, replacement_id):
        req = self._req(request, replacement_id)
        program = req.shift.shelter.program
        if self.action == "claim":
            family, err = _member_family(request, program)
            if err:
                return err
            from apps.programs.access import BLOCKED_CODE, BLOCKED_DETAIL, family_blocked

            if family_blocked(program, family):
                return Response({"detail": BLOCKED_DETAIL,
                                 "code": BLOCKED_CODE}, status=403)
            if family.id == req.requested_by_family_id:
                return Response(
                    {"detail": "Your family is the one asking for a "
                               "replacement."}, status=400)
            if req.status != ReplacementRequest.Status.OPEN:
                return Response(
                    {"detail": "This replacement was already claimed."},
                    status=409)
            req.claimed_by_family = family
            req.claimed_at = timezone.now()
            req.status = ReplacementRequest.Status.CLAIMED
            try:
                req.save(update_fields=["claimed_by_family", "claimed_at",
                                        "status", "updated_at"])
            except IntegrityError:
                return Response({"detail": "Claim conflict; try again."},
                                status=409)
            services.notify_family(
                req.requested_by_family,
                f"{family.name} offered to take your {req.shift.shelter.name} "
                f"shift on {req.shift.date:%b %d}. Please confirm in the app.",
                program=program, reference_id=req.id, shift=req.shift)
        elif self.action == "confirm":
            if not self._is_original_or_coordinator(request, req):
                return Response(
                    {"detail": "Only the original family or the shelter "
                               "coordinator can confirm."}, status=403)
            try:
                req = services.confirm_replacement(req, actor=request.user)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=409)
        elif self.action == "decline-claim":
            if not self._is_original_or_coordinator(request, req):
                return Response(
                    {"detail": "Only the original family or the shelter "
                               "coordinator can decline a claim."}, status=403)
            if req.status != ReplacementRequest.Status.CLAIMED:
                return Response({"detail": "No claim to decline."}, status=409)
            claimant = req.claimed_by_family
            req.claimed_by_family = None
            req.claimed_at = None
            req.status = ReplacementRequest.Status.OPEN
            req.save(update_fields=["claimed_by_family", "claimed_at",
                                    "status", "updated_at"])
            if claimant:
                services.notify_family(
                    claimant,
                    f"Thank you for offering; the {req.shift.shelter.name} "
                    f"replacement on {req.shift.date:%b %d} is still open "
                    f"for another family.",
                    program=program, reference_id=req.id, shift=req.shift)
        elif self.action == "cancel":
            if not self._is_original_or_coordinator(request, req):
                return Response(
                    {"detail": "Only the original family or the shelter "
                               "coordinator can cancel."}, status=403)
            if req.status in (ReplacementRequest.Status.CONFIRMED,
                              ReplacementRequest.Status.CANCELLED):
                return Response({"detail": "Already closed."}, status=409)
            claimant = req.claimed_by_family
            req.status = ReplacementRequest.Status.CANCELLED
            req.save(update_fields=["status", "updated_at"])
            actor_family = get_user_family(request.user)
            for fam in {req.requested_by_family_id:
                        req.requested_by_family,
                        getattr(claimant, "id", None): claimant}.values():
                if fam is None or (actor_family
                                   and fam.id == actor_family.id):
                    continue
                services.notify_family(
                    fam,
                    f"The replacement request for "
                    f"{req.shift.shelter.name} on "
                    f"{req.shift.date:%b %d} was cancelled.",
                    program=program, reference_id=req.id,
                    shift=req.shift,
                    reference_type="replacement_request",
                    dedupe_key=f"replacement_cancelled:{req.id}:"
                               f"{fam.id}")
            services.notify_organizers(
                program,
                f"The replacement request for "
                f"{req.shift.shelter.name} on {req.shift.date:%b %d} "
                "was cancelled.",
                actor=request.user, shelters=[req.shift.shelter],
                reference_type="replacement_request",
                reference_id=req.id,
                dedupe_prefix=f"replacement_cancelled_org:{req.id}")
        return Response(ReplacementRequestSerializer(
            req, context={"request": request}).data)


class PartyDetailView(APIView):
    """GET parties/{id}/ — host invite card. Address only for host,
    accepted guests, shelter coordinator, or program supervisor."""

    serializer_class = CookingPartySerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="parties_detail_retrieve")
    def get(self, request, party_id):
        party = get_object_or_404(
            CookingParty.objects.select_related(
                "host_family", "program", "shift__shelter__program")
            .prefetch_related("menu_items", "join_requests__family"),
            pk=party_id)
        program = party.program or (
            party.shift.shelter.program if party.shift_id else None)
        if program is not None and not can_access_program(request.user, program):
            raise Http404("Party not found.")
        data = CookingPartySerializer(party, context={"request": request}).data
        meals = party.total_meals or (
            party.shift.meals_needed if party.shift_id else None)
        menu = []
        party_menu = list(party.menu_items.all())
        if party.shift_id and services.primary_of(
                party.shift).menu_mode != "in_app":
            party_menu = []
        elif not party_menu and party.shift_id:
            party_menu = list(party.shift.menu_items.all())
        for item in party_menu:
            entry = MenuItemSerializer(item).data
            entry["batches_needed"] = (
                math.ceil(meals / item.serves) if meals and item.serves else None)
            entry["quantity_for_meals"] = meals
            menu.append(entry)
        family = get_user_family(request.user)
        is_host = bool(family and family.id == party.host_family_id)
        data["invite_card"] = {
            "date": str(party.date), "start_time": data["start_time"],
            "title": party.title,
            "shelter": ({"id": str(party.shift.shelter_id),
                         "name": party.shift.shelter.name,
                         "address": party.shift.shelter.address,
                         "city": party.shift.shelter.city}
                        if party.shift_id else None),
            "host_family": data["host_family"],
            "shelters": data.get("group_shelters") or [],
            "linked_shifts": data.get("linked_shifts") or [],
            "total_meals": party.total_meals,
            "menu": menu, "meals_needed": meals,
            "capacity_guests": party.capacity_guests,
            "accepted_guest_count": party.accepted_guest_count,
            "spots_left": max(party.capacity_guests
                              - party.accepted_guest_count, 0),
            # Serializer already nulls address unless host/accepted/
            # coordinator-of-program; invite card mirrors that exactly.
            "address": data["address"], "is_host": is_host,
        }
        if is_host or (party.shift_id and can_coordinate_shelter(
                request.user, party.shift.shelter)):
            data["join_requests"] = JoinRequestSerializer(
                party.join_requests.all(), many=True).data
        return Response(data)


class PartyJoinRequestsView(APIView):
    """GET parties/{id}/join-requests/ — host/coordinator list.
    (POST join lives in shifts.views.PartyJoinRequestView.)"""

    serializer_class = JoinRequestSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, party_id):
        party = get_object_or_404(
            CookingParty.objects.select_related("shift__shelter__program"),
            pk=party_id)
        program = party.program or (
            party.shift.shelter.program if party.shift_id else None)
        if program is not None and not can_access_program(request.user, program):
            raise Http404("Party not found.")
        family = get_user_family(request.user)
        is_host = bool(family and family.id == party.host_family_id)
        is_coord = bool(party.shift_id and can_coordinate_shelter(
            request.user, party.shift.shelter))
        if not (is_host or is_coord):
            return Response(
                {"detail": "Only the host or an organizer can see "
                           "join requests."}, status=403)
        return Response(JoinRequestSerializer(
            party.join_requests.select_related("family"), many=True).data)
