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
    """POST shifts/{id}/message-team/ {preset} — host/organizer
    preset update to the team, rate-limited."""

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        if not host_workspace.can_edit_plan(request.user, shift):
            return Response(
                {"detail": "Only the host family or an organizer "
                           "can message the team."}, status=403)
        try:
            sent = host_workspace.message_team(
                shift, request.user,
                (request.data or {}).get("preset") or "")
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
