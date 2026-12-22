"""Organizer API + public page for staging WhatsApp simulation links.

Organizer: POST/GET /api/v1/simulation-links/ and
POST /api/v1/simulation-links/<id>/revoke/ (coordinator/supervisor,
scoped to their shelter/program; create/list refuse outside
staging/local, revoke stays available so a link can always be killed).

Public: GET/POST /simulate/<token>/ — no login, the bearer token is
the credential, clearly labelled staging simulation. Invalid,
expired, revoked, wrong-scope and production all get the same
generic 404. Rate limited per token+IP like party action links.
"""
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .action_links import rate_limited, record_use
from .models import VolunteerActionToken
from .serializers import ShiftSerializer
from .simulation import (
    SimulationActionError,
    SimulationError,
    create_simulation_link,
    link_payload,
    link_scope_allowed,
    perform_action,
    record_result,
    resolve_scope,
    resolve_simulation_token,
    simulation_context,
    simulation_enabled,
)


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def _not_found(request):
    if _wants_json(request):
        return JsonResponse({"detail": "This link is not valid."}, status=404)
    return HttpResponse(
        "<h1>Link not valid</h1><p>This link may have expired or been "
        "revoked. Please ask your organizer for a new one.</p>",
        status=404, content_type="text/html")


class SimulationLinksView(APIView):
    """POST simulation-links/ {kind, family_id?, shift_id?, offer_id?,
    replacement_id?, party_id?, member_id?, join_request_id?,
    program_slug?, expires_in_hours?} -> {id, kind, url, ...} (URL
    shown once). GET lists recent link metadata in the caller's
    scope (never raw tokens/URLs). Staging/local only."""

    serializer_class = ShiftSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            scope = resolve_scope(request.data, request.user)
            token, _raw, url = create_simulation_link(
                scope, created_by=request.user,
                expires_in_hours=request.data.get("expires_in_hours"))
        except SimulationError as exc:
            return Response({"detail": exc.message}, status=exc.status)
        return Response(link_payload(token, url=url), status=201)

    def get(self, request):
        if not simulation_enabled():
            raise Http404("Not found.")
        qs = VolunteerActionToken.objects.select_related(
            "family", "program", "shift__shelter__program").exclude(
            kind="").order_by("-created_at")
        if request.query_params.get("program"):
            qs = qs.filter(program__slug=request.query_params["program"])
        if request.query_params.get("kind"):
            qs = qs.filter(kind=request.query_params["kind"])
        rows = [t for t in qs[:200] if link_scope_allowed(request.user, t)]
        return Response([link_payload(t) for t in rows[:50]])


class SimulationLinkRevokeView(APIView):
    """POST simulation-links/<id>/revoke/ — scoped organizer.

    Deliberately not environment-gated: killing a link must work
    even if the environment was flipped to production after minting.
    """

    serializer_class = ShiftSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request, token_id):
        token = get_object_or_404(
            VolunteerActionToken.objects.select_related(
                "family", "program", "shift__shelter__program").exclude(
                kind=""),
            pk=token_id)
        if not link_scope_allowed(request.user, token):
            raise Http404("Simulation link not found.")
        if token.revoked_at is None:
            token.revoked_at = timezone.now()
            token.save(update_fields=["revoked_at", "updated_at"])
        return Response(link_payload(token))


class SimulationPageView(View):
    """GET /simulate/<token>/ simulation page; POST one reply action."""

    def _token(self, request, raw_token):
        if rate_limited(request, raw_token):
            return None, HttpResponse("Too many requests.", status=429)
        token = resolve_simulation_token(raw_token)
        if token is None:
            return None, _not_found(request)
        return token, None

    def _render(self, request, token, status=200, result="", error="",
                otp_code=""):
        context = simulation_context(token)
        context.update({
            "result": result or token.last_result,
            "error": error, "otp_code": otp_code,
        })
        if _wants_json(request):
            data = {
                "simulation": True,
                "environment": context["environment_label"].lower(),
                "kind": token.kind, "kind_label": context["kind_label"],
                "title": context["title"], "message": context["message"],
                "details": [{"label": label, "value": value}
                            for label, value in context["details"]],
                "state": context["state"],
                "actions": [a["value"] for a in context["actions"]],
                "alternates": [
                    {"shift_id": str(s.id), "date": str(s.date),
                     "shelter": s.shelter.name}
                    for s in context["alternates"]],
                "join_requests": context["join_requests"],
                "result": context["result"], "error": error,
                "last_action": token.last_action,
                "expires_at": token.expires_at.isoformat(),
            }
            if otp_code:
                data["staging_code"] = otp_code
            return JsonResponse(data, status=status)
        return render(request, "shifts/simulation.html", context,
                      status=status)

    def get(self, request, raw_token):
        token, err = self._token(request, raw_token)
        if err:
            return err
        record_use(token)
        return self._render(request, token)

    def post(self, request, raw_token):
        token, err = self._token(request, raw_token)
        if err:
            return err
        action = str(request.POST.get("action") or "")
        try:
            outcome = perform_action(
                token, action, request.POST, request.FILES)
        except SimulationActionError as exc:
            if exc.status == 404:
                return _not_found(request)
            return self._render(request, token, status=exc.status,
                                error=exc.message)
        record_result(token, action, outcome["result"])
        token.refresh_from_db()
        if outcome.get("otp_code"):
            # Shown once, in this response only; never in a URL or
            # stored on the link.
            return self._render(request, token, result=outcome["result"],
                                otp_code=outcome["otp_code"])
        if _wants_json(request):
            return self._render(request, token, result=outcome["result"])
        # Post/redirect/get: refreshing the result page never replays
        # the reply (upload, claim, keyword) a second time.
        return redirect(f"/simulate/{raw_token}/?done=1")
