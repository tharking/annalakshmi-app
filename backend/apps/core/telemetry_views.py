"""Telemetry Phase A ingest + organizer dashboard API.

Ingest requires sign-in so the hashed family id is computed
server-side from the account (client-supplied identity is never
trusted) and the diagnostics opt-out can be respected server-side.
Dashboard is organizer-only and aggregates only.
"""
from django.conf import settings
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import IsCoordinatorOrAdmin, get_user_family
from .telemetry import (
    dashboard_payload,
    diagnostics_opted_out,
    rate_limited,
    store_client_error,
    store_telemetry_events,
)

MAX_EVENT_BATCH = 100


def _identity(request, family):
    return str(family.id) if family else f"user:{request.user.id}"


class ClientErrorIngestView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if diagnostics_opted_out(request.user):
            return Response({"accepted": 0, "opted_out": True},
                            status=status.HTTP_202_ACCEPTED)
        family = get_user_family(request.user)
        limit = getattr(settings, "TELEMETRY_ERROR_RATE_LIMIT_PER_HOUR", 60)
        if rate_limited("errors", _identity(request, family), limit):
            return Response({"detail": "rate_limited"},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        payload = request.data if isinstance(request.data, dict) else {}
        row = store_client_error(payload, family)
        if row is None:
            return Response({"detail": "invalid_error_report"},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({"accepted": 1}, status=status.HTTP_202_ACCEPTED)


class TelemetryEventIngestView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if diagnostics_opted_out(request.user):
            return Response({"accepted": 0, "rejected": 0,
                             "opted_out": True},
                            status=status.HTTP_202_ACCEPTED)
        family = get_user_family(request.user)
        limit = getattr(settings, "TELEMETRY_EVENT_RATE_LIMIT_PER_HOUR", 600)
        if rate_limited("events", _identity(request, family), limit):
            return Response({"detail": "rate_limited"},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        data = request.data if isinstance(request.data, dict) else {}
        payloads = data.get("events")
        if not isinstance(payloads, list) or not payloads:
            return Response({"detail": "events list required"},
                            status=status.HTTP_400_BAD_REQUEST)
        if len(payloads) > MAX_EVENT_BATCH:
            return Response({"detail": "batch too large"},
                            status=status.HTTP_400_BAD_REQUEST)
        # Shared client meta may ride at batch level; per-event wins.
        shared = {k: data[k] for k in
                  ("app_version", "build_number", "ota_update_id", "platform")
                  if k in data}
        merged = [{**shared, **p} if isinstance(p, dict) else p
                  for p in payloads]
        stored, rejected = store_telemetry_events(merged, family)
        return Response({"accepted": stored, "rejected": rejected},
                        status=status.HTTP_202_ACCEPTED)


class OrganizerHealthUsageView(APIView):
    permission_classes = [IsCoordinatorOrAdmin]

    def get(self, request):
        try:
            days = int(request.query_params.get("days", 7))
        except ValueError:
            days = 7
        shelter_id = request.query_params.get("shelter_id") or None
        from apps.core.test_families import show_test_data

        return Response(dashboard_payload(
            days=days, shelter_id=shelter_id,
            show_test=show_test_data(request)))
