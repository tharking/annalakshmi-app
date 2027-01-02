"""Host workspace endpoints (Kamal, Jan 1 2027)."""
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import host_workspace
from .role_views import shift_or_404
from .serializers import ShiftSerializer


class HostPlanView(APIView):
    """PATCH shifts/{id}/host-plan/ — host or organizer edits the
    plan (cooking/pickup, role toggles/cap, payment scope)."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_edit_plan(request.user, shift):
            return Response(
                {"detail": "Only the host family or an organizer "
                           "can edit the host plan."}, status=403)
        try:
            primary = host_workspace.update_host_plan(
                shift, request.user, request.data or {})
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(ShiftSerializer(
            primary, context={"request": request}).data)


class TeamInvitesView(APIView):
    """GET/POST shifts/{id}/team-invites/ — host or organizer
    named invites (contributor/delivery). GET returns pending
    count only; declines/history stay organizer Ring 3."""

    permission_classes = [IsAuthenticated]

    def get(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_edit_plan(request.user, shift):
            return Response(
                {"detail": "Only the host family or an organizer "
                           "can invite the team."}, status=403)
        return Response(host_workspace.team_invite_state(
            request.user, shift))

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_edit_plan(request.user, shift):
            return Response(
                {"detail": "Only the host family or an organizer "
                           "can invite the team."}, status=403)
        try:
            created, skipped = host_workspace.invite_team_families(
                shift, request.user,
                (request.data or {}).get("family_ids"),
                (request.data or {}).get("role") or "contributor")
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        payload = host_workspace.team_invite_state(
            request.user, shift)
        payload["created_count"] = len(created)
        payload["skipped"] = skipped
        return Response(payload, status=201 if created else 200)


class HandedOverView(APIView):
    """POST shifts/{id}/handed-over/ {handed_over?: bool}."""

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_edit_plan(request.user, shift):
            return Response(
                {"detail": "Only the host family or an organizer "
                           "can mark handed over."}, status=403)
        primary = host_workspace.set_handed_over(
            shift, request.user,
            handed_over=bool((request.data or {}).get(
                "handed_over", True)))
        return Response(ShiftSerializer(
            primary, context={"request": request}).data)


class MessageTeamView(APIView):
    """POST shifts/{id}/message-team/ {text} — any team member
    or organizer, free text to Messages list + push."""

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_message_team(request.user, shift):
            return Response(
                {"detail": "Only this Signup team and organizers "
                           "can message the team."}, status=403)
        try:
            sent = host_workspace.message_team(
                shift, request.user,
                (request.data or {}).get("text") or "")
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        payload = host_workspace.activity_payload(
            request.user, shift)
        payload["sent_count"] = sent
        return Response(payload, status=201)


class ActivityLogView(APIView):
    """GET shifts/{id}/activity/ — team + organizers (Ring 2)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, shift_id):
        from apps.core.permissions import is_coordinator

        from . import services

        shift = shift_or_404(request, shift_id)
        primary = services.primary_of(shift)
        if not (services.is_team_member(request.user, primary)
                or is_coordinator(
                    request.user,
                    program=primary.shelter.program)):
            return Response(
                {"detail": "Activity is for the Signup team and "
                           "organizers only."}, status=403)
        return Response(host_workspace.activity_payload(
            request.user, shift))


class ThankYouPreviewView(APIView):
    """GET shifts/{id}/thank-you-preview/ — host/organizer
    preview; organizer still posts."""

    permission_classes = [IsAuthenticated]

    def get(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_edit_plan(request.user, shift):
            return Response(
                {"detail": "Thank-you preview is for the host "
                           "family and organizers only."},
                status=403)
        return Response(host_workspace.thank_you_preview(
            request.user, shift))


class ThankYouFlagPicView(APIView):
    """POST shifts/{id}/thank-you-preview/flag-pic/
    {photo_id, reason?} — host flags, organizer decides."""

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.is_host(request.user, shift):
            return Response(
                {"detail": "Only the host family can flag a "
                           "thank-you pic."}, status=403)
        try:
            host_workspace.flag_thank_you_pic(
                shift, request.user,
                (request.data or {}).get("photo_id"),
                (request.data or {}).get("reason") or "")
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(host_workspace.thank_you_preview(
            request.user, shift))


class _OrganizerOnly(APIView):
    permission_classes = [IsAuthenticated]

    def organizer_shift(self, request, shift_id):
        from apps.core.permissions import is_coordinator

        from . import services

        shift = shift_or_404(request, shift_id)
        primary = services.primary_of(shift)
        if not is_coordinator(
                request.user, program=primary.shelter.program):
            return None, Response(
                {"detail": "Only an organizer can do this. "
                           "Message an organizer outside the app "
                           "if a change is needed."}, status=403)
        return primary, None


class OrganizerEditSignupView(_OrganizerOnly):
    """PATCH shifts/{id}/organizer-edit/ {date?, meals_needed?,
    shelter_shift_id?} — direct, no change request."""

    def patch(self, request, shift_id):
        primary, err = self.organizer_shift(request, shift_id)
        if err:
            return err
        try:
            primary = host_workspace.organizer_edit_signup(
                primary, request.user, request.data or {})
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response(ShiftSerializer(
            primary, context={"request": request}).data)


class OrganizerAddShelterView(_OrganizerOnly):
    """POST shifts/{id}/add-shelter/ {shelter_id, meals_needed?}."""

    def post(self, request, shift_id):
        primary, err = self.organizer_shift(request, shift_id)
        if err:
            return err
        meals = (request.data or {}).get("meals_needed")
        if meals is not None and (isinstance(meals, bool)
                                  or not isinstance(meals, int)
                                  or not (1 <= meals <= 1000)):
            return Response(
                {"detail": "meals_needed must be 1-1000."},
                status=400)
        try:
            summary = host_workspace.organizer_add_shelter(
                primary, request.user,
                (request.data or {}).get("shelter_id"), meals)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        primary.refresh_from_db()
        summary = dict(summary)
        summary["shift"] = ShiftSerializer(
            primary, context={"request": request}).data
        return Response(summary, status=201)


class OrganizerCancelSignupView(_OrganizerOnly):
    """POST shifts/{id}/cancel/ {reason?} — soft-cancel."""

    def post(self, request, shift_id):
        primary, err = self.organizer_shift(request, shift_id)
        if err:
            return err
        try:
            primary = host_workspace.organizer_cancel_signup(
                primary, request.user,
                (request.data or {}).get("reason") or "")
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response(ShiftSerializer(
            primary, context={"request": request}).data)


class RemoveTeamMemberView(APIView):
    """POST shifts/{id}/remove-team-member/ {family_id, role} —
    host removes contributor/delivery; organizer anyone."""

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        try:
            primary = host_workspace.remove_team_member(
                shift, request.user,
                (request.data or {}).get("family_id"),
                (request.data or {}).get("role") or "")
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=403)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response(ShiftSerializer(
            primary, context={"request": request}).data)
