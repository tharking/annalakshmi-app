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
