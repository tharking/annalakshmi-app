"""Onboarding API views (thin; logic in onboarding.py).

All signed-in except the public invite landing. Every mutating
endpoint returns the full onboarding state so the app can render
the next step from one response.
"""
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family

from . import onboarding
from .onboarding import OnboardingError


def _error(exc):
    data = {"detail": exc.detail, "code": exc.code}
    data.update(exc.extra)
    return Response(data, status=exc.status)


class OnboardingStateView(APIView):
    """GET onboarding/state/ -- needs_name / needs_program /
    needs_family_setup, skipped+resumable flags, confirmation card,
    pending join request, same-last-name suggestions."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(onboarding.state_payload(request.user))


class OnboardingNameView(APIView):
    """POST onboarding/name/ {first_name, last_name}"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            return Response(onboarding.submit_name(
                request.user, request.data.get("first_name"),
                request.data.get("last_name")))
        except OnboardingError as exc:
            return _error(exc)


class OnboardingProgramsView(APIView):
    """GET onboarding/programs/ -- every active program (picker)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.programs.models import Program

        family = get_user_family(request.user)
        joined_ids = {p.id for p in onboarding._joined_programs(family)}
        return Response({"results": [
            onboarding.program_payload(p, joined=p.id in joined_ids)
            for p in Program.objects.filter(
                is_active=True).order_by("name")]})


class OnboardingProgramPickView(APIView):
    """POST onboarding/program/ {program_slug?} -- pick, or
    auto-assign (link context / single program)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            return Response(onboarding.pick_program(
                request.user, request.data.get("program_slug") or None))
        except OnboardingError as exc:
            return _error(exc)


class OnboardingProgramSkipView(APIView):
    """Kept for old app versions: program skip no longer exists,
    joining a program is required (409 program_required)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            return Response(onboarding.skip_program(request.user))
        except OnboardingError as exc:
            return _error(exc)


class OnboardingFamilySuggestionsView(APIView):
    """GET onboarding/family-suggestions/ -- same-last-name families,
    privacy payload only."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"results":
                         onboarding.same_last_name_suggestions(
                             request.user)})


class OnboardingFamilyCreateView(APIView):
    """POST onboarding/family/ {last_name?|family_name?,
    members?: [{name, phone?, relationship?, is_minor?}],
    skip_members?}"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            return Response(onboarding.create_family_group(
                request.user, request.data), status=201)
        except OnboardingError as exc:
            return _error(exc)


class OnboardingFamilySkipView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        return Response(onboarding.skip_family(request.user))


class OnboardingContextView(APIView):
    """POST onboarding/context/ {program_slug? |
    family_invite_token? | signup_invite_token?, role?, source?}
    Stores link context; returns state with the confirmation card.
    Nothing joins until onboarding/confirm/."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            return Response(onboarding.set_context(
                request.user, request.data))
        except OnboardingError as exc:
            return _error(exc)


class OnboardingConfirmView(APIView):
    """POST onboarding/confirm/ {role?} -- join what the
    confirmation card showed."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            return Response(onboarding.confirm_context(
                request.user, role=request.data.get("role") or None,
                estimates=request.data))
        except OnboardingError as exc:
            return _error(exc)


class FamilyInviteCreateView(APIView):
    """POST families/me/invites/ {invited_name?, invited_phone?}
    Adult member invites someone into their family (direct add on
    redeem, no approval). Raw token returned once."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response({"detail": "No family yet."}, status=404)
        member = getattr(request.user, "family_member", None)
        if member is None or member.family_id != family.id \
                or member.is_minor:
            return Response(
                {"detail": "Only an adult member of this family can "
                           "send a family invite.",
                 "code": "not_family_adult"}, status=403)
        joined = onboarding._joined_programs(family)
        invite, raw = onboarding.create_invite(
            request.user, family=family,
            program=joined[0] if joined else None,
            invited_name=request.data.get("invited_name", ""),
            invited_phone=request.data.get("invited_phone", ""))
        return Response(onboarding.invite_created_payload(invite, raw),
                        status=201)


class ProgramOnboardingInviteCreateView(APIView):
    """POST programs/{slug}/onboarding-invites/
    {invited_name?, invited_phone?} -- organizer adding a volunteer
    by link. Redeeming joins the program; family setup follows."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        from apps.programs.views import _program_or_404

        program = _program_or_404(request, slug, manage=True)
        invite, raw = onboarding.create_invite(
            request.user, program=program,
            invited_name=request.data.get("invited_name", ""),
            invited_phone=request.data.get("invited_phone", ""))
        return Response(onboarding.invite_created_payload(invite, raw),
                        status=201)


class FamilyInviteLandingView(APIView):
    """GET onboarding/invites/{token}/ -- public, privacy-safe
    landing for a family/organizer invite link."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, raw_token):
        invite = onboarding.resolve_invite(raw_token)
        if invite is None:
            return Response(
                {"detail": "This invite link is not valid.",
                 "code": "invite_not_found"}, status=404)
        return Response(onboarding.invite_preview_payload(invite))
