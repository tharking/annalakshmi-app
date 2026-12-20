"""One-tap Meta connect API (see meta_connect.py for the flow).

- POST programs/{slug}/meta-connect/start/      supervisor
- GET  programs/{slug}/meta-connect/status/     supervisor (?health=1)
- POST programs/{slug}/meta-connect/complete/   supervisor (JS SDK code)
- GET  programs/{slug}/meta-connect/sessions/{session_id}/
                                                supervisor, session owner
- POST programs/{slug}/meta-connect/sessions/{session_id}/select/
                                                supervisor, session owner
- POST programs/{slug}/meta-connect/disconnect/ supervisor
- GET  meta/connect/callback/                   public (signed state)

Cross-program access is 404 (other programs stay invisible), and a
session is visible only to the supervisor who started it. Tokens and
codes never appear in any response or redirect.
"""
import urllib.parse

from django.http import HttpResponseRedirect
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import meta_connect
from .meta_connect import MetaConnectError
from .models import MetaConnectSession
from .serializers import ChannelConfigSerializer
from .views import _program_or_404


def _error(exc):
    return Response({"detail": exc.message, "code": exc.code},
                    status=exc.http_status)


def _rate_limited_response():
    return _error(MetaConnectError("rate_limited", http_status=429))


def _own_session_or_none(program, user, session_id):
    """Session only for its owner in this program; anything else is
    indistinguishable from nonexistent (404)."""
    return (MetaConnectSession.objects
            .select_related("program", "user")
            .filter(pk=session_id, program=program, user=user).first())


def _not_found():
    return Response({"detail": "Connect session not found.",
                     "code": "session_not_found"}, status=404)


def _as_bool(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


class MetaConnectStartView(APIView):
    """POST {channel: whatsapp|facebook} -> authorization URL for the
    browser/web-view flow plus sdk_config for the JS SDK flow, both
    bound to the same session. 503 when the server has no Meta app /
    config id for that channel."""

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="meta_connect_start")
    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        channel = str(request.data.get("channel") or "")
        if channel not in meta_connect.CHANNELS:
            return _error(MetaConnectError("invalid_channel"))
        if meta_connect.rate_limited(
                request, "start", identifier=str(request.user.id), limit=10):
            return _rate_limited_response()
        try:
            session = meta_connect.create_session(
                program, request.user, channel)
        except MetaConnectError as exc:
            return _error(exc)
        return Response({
            "session_id": str(session.id),
            "channel": session.channel,
            "authorization_url": meta_connect.authorization_url(session),
            "sdk_config": meta_connect.sdk_config(channel),
            "redirect_uri": meta_connect.redirect_uri(),
            "expires_at": session.expires_at.isoformat(),
        }, status=201)


class MetaConnectStatusView(APIView):
    """Masked per-channel connection status. ?health=1 additionally
    runs a debug_token check per stored token (validity/expiry/scopes,
    never token values)."""

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="meta_connect_status")
    def get(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        health = _as_bool(request.query_params.get("health"))
        return Response(meta_connect.status_payload(program, health=health))


class MetaConnectCompleteView(APIView):
    """POST {session_id, code}: JS SDK flow completion. The code from
    FB.login is exchanged server-side; response is the session payload
    with token-free assets ready for selection."""

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="meta_connect_complete")
    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        session_id = request.data.get("session_id")
        code = request.data.get("code")
        if not session_id or not code:
            return Response(
                {"detail": "session_id and code are required.",
                 "code": "missing_code"}, status=400)
        if meta_connect.rate_limited(
                request, "complete", identifier=str(request.user.id),
                limit=10):
            return _rate_limited_response()
        session = _own_session_or_none(program, request.user, session_id)
        if session is None:
            return _not_found()
        try:
            meta_connect.complete_session(session, str(code))
        except MetaConnectError as exc:
            return _error(exc)
        return Response(meta_connect.session_payload(session))


class MetaConnectSessionView(APIView):
    """GET one session (owner only): status + token-free assets."""

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="meta_connect_session")
    def get(self, request, slug, session_id):
        program = _program_or_404(request, slug, manage=True)
        session = _own_session_or_none(program, request.user, session_id)
        if session is None:
            return _not_found()
        return Response(meta_connect.session_payload(session))


class MetaConnectSelectView(APIView):
    """POST the chosen asset. WhatsApp: {waba_id, phone_number_id}.
    Facebook: {page_id, connect_instagram}. A single-asset result
    still goes through select (the client auto-selects), so there is
    exactly one persistence path. Connecting never enables the
    channel or changes posting_mode."""

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="meta_connect_select")
    def post(self, request, slug, session_id):
        program = _program_or_404(request, slug, manage=True)
        session = _own_session_or_none(program, request.user, session_id)
        if session is None:
            return _not_found()
        try:
            if session.channel == "whatsapp":
                waba_id = request.data.get("waba_id")
                phone_number_id = request.data.get("phone_number_id")
                if not waba_id or not phone_number_id:
                    return Response(
                        {"detail": "waba_id and phone_number_id are "
                                   "required.",
                         "code": "invalid_selection"}, status=400)
                config, setup = meta_connect.select_whatsapp(
                    session, waba_id, phone_number_id, request.user)
            else:
                page_id = request.data.get("page_id")
                if not page_id:
                    return Response(
                        {"detail": "page_id is required.",
                         "code": "invalid_selection"}, status=400)
                config, setup = meta_connect.select_facebook(
                    session, page_id,
                    _as_bool(request.data.get("connect_instagram")),
                    request.user)
        except MetaConnectError as exc:
            return _error(exc)
        return Response({
            "session_id": str(session.id),
            "channel": session.channel,
            "status": MetaConnectSession.Status.COMPLETED,
            "setup": setup,
            "channel_config": ChannelConfigSerializer(config).data,
        })


class MetaConnectDisconnectView(APIView):
    """POST {channel: whatsapp|facebook|instagram, revoke?: bool}.
    Clears that channel's IDs/secrets, disables it, optionally revokes
    permissions at Meta (best-effort), returns the status payload."""

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    @extend_schema(operation_id="meta_connect_disconnect")
    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        channel = str(request.data.get("channel") or "")
        if channel not in meta_connect.DISCONNECT_CHANNELS:
            return _error(MetaConnectError("invalid_channel"))
        try:
            meta_connect.disconnect_channel(
                program, channel, request.user,
                revoke=_as_bool(request.data.get("revoke")))
        except MetaConnectError as exc:
            return _error(exc)
        return Response(meta_connect.status_payload(program))


class _AppRedirectResponse(HttpResponseRedirect):
    """Redirect to the app deep link. Django blocks non-http schemes
    by default; allow exactly the scheme of the server-configured
    return URL (annalakshmi:// by default), nothing user-supplied."""

    def __init__(self, redirect_to, *args, **kwargs):
        scheme = urllib.parse.urlparse(redirect_to).scheme
        if scheme:
            self.allowed_schemes = [
                *HttpResponseRedirect.allowed_schemes, scheme]
        super().__init__(redirect_to, *args, **kwargs)


def _app_redirect(params):
    """Deep-link back into the app. Only session_id/status/code ever
    ride along: never the OAuth code, state, or any token."""
    base = meta_connect.app_return_url()
    separator = "&" if "?" in base else "?"
    return _AppRedirectResponse(
        f"{base}{separator}{urllib.parse.urlencode(params)}")


class MetaConnectCallbackView(APIView):
    """GET meta/connect/callback/?code=...&state=... (public).

    Meta redirects the supervisor's browser here after the dialog.
    Trust comes from the signed, session-bound state, not from any
    login: the code is exchanged, assets stored encrypted, and the
    browser is redirected to the app deep link with just the session
    id and outcome. Every failure is a generic error code.
    """

    serializer_class = ChannelConfigSerializer
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(operation_id="meta_connect_callback")
    def get(self, request):
        state = request.query_params.get("state") or ""
        if meta_connect.rate_limited(
                request, "callback", identifier=state, limit=20):
            return _app_redirect({"status": "error", "code": "rate_limited"})
        try:
            session = meta_connect.verify_state(state)
        except MetaConnectError as exc:
            return _app_redirect({"status": "error", "code": exc.code})
        session_id = str(session.id)
        if request.query_params.get("error"):
            # Supervisor cancelled / denied at Meta.
            if session.status == MetaConnectSession.Status.PENDING_AUTH:
                meta_connect.fail_session(session, "authorization_denied")
            return _app_redirect({
                "session_id": session_id, "status": "error",
                "code": "authorization_denied"})
        if meta_connect.expire_if_needed(session):
            return _app_redirect({
                "session_id": session_id, "status": "error",
                "code": "session_expired"})
        if session.status == MetaConnectSession.Status.ASSETS_PENDING:
            # Duplicate callback delivery: assets are already stored,
            # the single-use code must not be exchanged again.
            return _app_redirect({
                "session_id": session_id, "status": "assets_pending"})
        if session.status != MetaConnectSession.Status.PENDING_AUTH:
            return _app_redirect({
                "session_id": session_id, "status": "error",
                "code": "invalid_session_status"})
        code = request.query_params.get("code") or ""
        if not code:
            meta_connect.fail_session(session, "missing_code")
            return _app_redirect({
                "session_id": session_id, "status": "error",
                "code": "missing_code"})
        try:
            meta_connect.complete_session(session, code)
        except MetaConnectError as exc:
            return _app_redirect({
                "session_id": session_id, "status": "error",
                "code": exc.code})
        return _app_redirect({
            "session_id": session_id, "status": "assets_pending"})
