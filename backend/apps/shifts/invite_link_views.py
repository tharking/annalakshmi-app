"""Generic organizer invite link endpoints (Phase 4).

- Organizer CRUD per Signup: coordinator of this shelter /
  program supervisor / admin only (same gate as the Phase 2
  invite dashboard). Create/rotate return the raw token + URLs
  once, for the share sheet; lists never carry a token.
- Public landing: no auth, safe fields only (see
  invite_links.public_landing_payload), rate limited per
  token + IP like the party action links.
- Redeem: authenticated; the family joins the team (and the
  program, if new) through the instant-confirmation path.
"""
from django.shortcuts import get_object_or_404
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.programs.permissions import can_access_program
from apps.shelters.role_views import require_coordinator

from . import invite_links, services
from .action_links import rate_limited
from .invite_links import InviteLinkError
from .models import SignupInviteLink
from .role_views import shift_or_404


def _error(exc):
    payload = {"detail": exc.detail, "code": exc.code}
    payload.update(exc.extra)
    return Response(payload, status=exc.status)


class ShiftInviteLinksView(APIView):
    """GET/POST shifts/{id}/invite-links/ (coordinator only).

    GET -> {shift_id, links: [organizer rows with redemptions]}
    POST {role_intent?, label?, max_uses?} -> 201 organizer row
    plus the one-time token/url/deep_link for sharing. Defaults:
    any open role, 7-day expiry (or Signup date), 10 uses.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        primary = services.primary_of(shift)
        links = (primary.invite_links
                 .select_related("created_by")
                 .prefetch_related("redemptions__family")
                 .order_by("-created_at"))
        return Response({
            "shift_id": str(primary.id),
            "links": [invite_links.organizer_link_payload(link)
                      for link in links],
        })

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            return err
        try:
            link, raw = invite_links.create_invite_link(
                shift, created_by=request.user,
                role_intent=request.data.get("role_intent") or "any",
                label=request.data.get("label") or "",
                max_uses=request.data.get("max_uses"))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(
            invite_links.organizer_link_payload(link, raw_token=raw),
            status=201)


class ShiftInviteLinkShareView(APIView):
    """POST shifts/{id}/invite-links/share/ (coordinator or host).

    One-tap shared link (Kamal, Dec 28 2026): create-or-reuse the
    Signup's single shared invitation link and return it for the
    OS share sheet. No label/max-uses/role input -- any role,
    365-day expiry, unlimited uses, auto label. Later taps return
    the SAME url with reused=true and no new row; after a revoke
    (or expiry) the next tap mints a fresh link/token. A linked
    shelter resolves to the primary Signup, same as create.

    Response: the organizer link row (id, shift_id, role_intent,
    label, is_shared, status, expires_at, max_uses=null, uses,
    remaining_uses=null, revoked_at, created_by, created_at,
    redemptions) plus token, url, deep_link and reused (bool).
    201 when created, 200 when reused.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, shift_id):
        shift = shift_or_404(request, shift_id)
        err = require_coordinator(request, shift.shelter)
        if err:
            # Cook-together folded into contributor: the host
            # family shares the invitation link instead of an
            # invite card. Public landing stays safe-fields only.
            family = get_user_family(request.user)
            host = services.slot_family(
                services.primary_of(shift), "cook")
            if family is None or host is None or family.id != host.id:
                return err
        try:
            link, raw, reused = \
                invite_links.get_or_create_shared_invite_link(
                    shift, created_by=request.user)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        payload = invite_links.organizer_link_payload(
            link, raw_token=raw)
        payload["reused"] = reused
        return Response(payload, status=200 if reused else 201)


class InviteLinkActionView(APIView):
    """POST invite-links/{id}/revoke/ | /rotate/ (coordinator of
    the link's shelter only). Rotate returns the new one-time
    token/URLs; the old token stops working immediately."""

    permission_classes = [IsAuthenticated]
    action = None  # revoke | rotate

    def post(self, request, link_id):
        link = get_object_or_404(
            SignupInviteLink.objects.select_related(
                "shift", "shift__shelter", "shift__shelter__program",
                "created_by"),
            pk=link_id)
        # Other-program links are invisible, like other shifts.
        if not can_access_program(request.user, link.program):
            return Response({"detail": "Not found."}, status=404)
        err = require_coordinator(request, link.shift.shelter)
        if err:
            return err
        if self.action == "revoke":
            invite_links.revoke_invite_link(link)
            return Response(invite_links.organizer_link_payload(link))
        link, raw = invite_links.rotate_invite_link(link)
        return Response(
            invite_links.organizer_link_payload(link, raw_token=raw))


class InviteLinkLandingView(APIView):
    """GET invite-links/<token>/ -- public landing, no login.

    Date, shelters + meals, total meals, open roles. Nameless
    teaser (3-ring privacy): never a name, address, phone, or
    payment handle before sign-in.
    Unknown tokens 404 generically; a known but revoked/expired/
    exhausted link still renders its status so the landing can
    explain, with no team details beyond the safe payload.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, raw_token):
        if rate_limited(request, raw_token):
            return Response(
                {"detail": "Too many requests. Please try again "
                           "in a minute."}, status=429)
        link = invite_links.resolve_invite_link(raw_token)
        if link is None:
            return Response(
                {"detail": "This invite link is not valid.",
                 "code": "link_not_found"}, status=404)
        return Response(invite_links.public_landing_payload(link))


class InviteLinkRedeemView(APIView):
    """POST invite-links/<token>/redeem/ {role?} -- signed-in
    family accepts a role into the Signup team. New families
    join the program as part of redemption (the link is the
    authorization). Filled roles return 409 role_filled with
    contributor/alternate options, never a waitlist."""

    permission_classes = [IsAuthenticated]

    def post(self, request, raw_token):
        if rate_limited(request, raw_token):
            return Response(
                {"detail": "Too many requests. Please try again "
                           "in a minute."}, status=429)
        family = get_user_family(request.user)
        try:
            result = invite_links.redeem_invite_link(
                raw_token, request.user, family,
                role=request.data.get("role"))
        except InviteLinkError as exc:
            return _error(exc)
        return Response(result, status=200)
