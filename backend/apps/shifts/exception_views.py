"""Organizer chase + exception endpoints (O4 / O11b).

- POST shifts/{id}/nudge/     waiting-for-pics checklist chase
- POST shifts/{id}/exception/ {kind: host_cancel|no_show|shelter_closure}
- POST shelters/{id}/closure/ cancel upcoming Signups + deactivate

All three are shelter-tight: coordinator of THIS shelter, program
supervisor, or global admin. Another shelter's coordinator gets 403,
another program 404.
"""
from django.conf import settings
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.shelters.role_views import require_coordinator, shelter_or_404

from . import services
from .role_views import shift_or_404
from .serializers import ShiftSerializer


def _truthy(value):
    return value is True or str(value or "").strip().lower() in (
        "true", "1", "yes")


class WaitingForPicsNudgeView(APIView):
    """POST shifts/{id}/nudge/ {force?} — message the host family
    exactly what is still missing (pics/attendees/meal/meals/name).

    Staging/local: forced console/simulation notification, no real
    WhatsApp. Blocked-by-policy sends return status=blocked with the
    reason instead of pretending a message went out.
    """

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        try:
            log, checklist = services.nudge_waiting_for_pics(
                shift, actor=request.user,
                force=_truthy(request.data.get("force")))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        return Response({
            "shift_id": str(shift.id),
            "checklist": checklist,
            "missing": checklist["missing"],
            "notification": {
                "id": str(log.id),
                "status": log.status,
                "template": log.template,
                "simulation": environment in ("staging", "local"),
                "environment": environment,
                "blocked_reason": (log.payload or {}).get(
                    "blocked_reason") or log.error or None,
                "created_at": log.created_at.isoformat(),
            },
            "detail": (
                "Nudge delivered in-app; WhatsApp was blocked "
                f"({(log.payload or {}).get('blocked_reason') or log.error})."
                if log.status == "blocked" else
                "Simulation nudge recorded (console only, no real "
                "WhatsApp sent)." if environment in ("staging", "local")
                else "Nudge sent to the host family."),
        })


class ShiftExceptionView(APIView):
    """POST shifts/{id}/exception/ {kind, note?}."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        try:
            summary = services.apply_shift_exception(
                shift, str(request.data.get("kind") or ""),
                actor=request.user,
                note=str(request.data.get("note") or ""))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=409)
        shift.refresh_from_db()
        summary["shift"] = ShiftSerializer(
            shift, context={"request": request}).data
        return Response(summary)


class ShelterClosureView(APIView):
    """POST shelters/{id}/closure/ {note?, cancel_upcoming?,
    deactivate?} — closure/renovation for the whole shelter."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, shelter_id):
        shelter = shelter_or_404(request, shelter_id)
        err = require_coordinator(request, shelter)
        if err:
            return err
        # Deactivating a shelter is setup-level for a plain
        # coordinator? No: the shelter's own coordinator is who
        # learns it closed; reopening is Edit shelter (supervisor).
        summary = services.close_shelter(
            shelter, actor=request.user,
            note=str(request.data.get("note") or ""),
            cancel_upcoming=_truthy(
                request.data.get("cancel_upcoming", True)),
            deactivate=_truthy(request.data.get("deactivate", True)))
        return Response(summary)
