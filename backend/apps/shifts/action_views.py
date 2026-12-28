"""Public action-link pages (no login) + link management API.

The bearer token in the URL is the credential. Invalid, expired,
revoked, or wrong-scope tokens all get the same generic 404.
Pages are mobile-friendly, branded per program, printable
(?download=1 saves the invite card as an HTML file).
"""
import math

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.programs.permissions import can_coordinate_shelter

from . import services
from .action_links import create_action_link, rate_limited, record_use, resolve_action_token
from .models import CookingParty, JoinRequest, Photo, VolunteerActionToken
from .serializers import ShiftSerializer


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


def _not_found(request):
    if _wants_json(request):
        return JsonResponse({"detail": "This link is not valid."}, status=404)
    return HttpResponse(
        "<h1>Link not valid</h1><p>This link may have expired or been "
        "revoked. Please ask your organizer for a new one.</p>",
        status=404, content_type="text/html")


def _invite_context(token):
    party, shift = token.party, token.shift
    if party is not None and shift is None:
        shift = party.shift
    program = token.program or (party.program if party else
                                shift.shelter.program if shift else None)
    if shift is not None:
        shift = services.primary_of(shift)
    meals = (party.total_meals if party and party.total_meals else
             services.group_total_meals(shift) if shift else None)
    items = list(party.menu_items.all()) if party else []
    if not items and shift:
        items = list(shift.menu_items.all())
    menu = [{"name": item.name, "description": item.description,
             "category": item.category, "serves": item.serves,
             "ingredients": item.ingredients, "supplies": item.supplies,
             "prep_steps": item.prep_steps,
             "prep_time_minutes": item.prep_time_minutes,
             "recipe_notes": item.recipe_notes, "allergens": item.allergens,
             "batches_needed": math.ceil(meals / item.serves)
             if meals and item.serves else None} for item in items]
    join_requests = []
    if party is not None and token.allows(
            VolunteerActionToken.Action.MANAGE_JOIN_REQUESTS):
        for join in party.join_requests.select_related("family").order_by(
                "created_at"):
            primary = join.family.members.filter(is_primary=True).first()
            first_name = (primary.name.split()[0] if primary and primary.name
                          else join.family.name.split()[0])
            join_requests.append({
                "id": str(join.id), "first_name": first_name,
                "guest_count": join.guest_count, "status": join.status})
    return {
        "program": program, "party": party, "shift": shift,
        "family": token.family, "menu": menu, "meals_needed": meals,
        "join_requests": join_requests, "token": token,
        "can_upload": token.allows(VolunteerActionToken.Action.UPLOAD_PHOTOS),
        "can_manage": token.allows(
            VolunteerActionToken.Action.MANAGE_JOIN_REQUESTS),
    }


class PartyActionLinkView(View):
    """GET /party/<token>/ invite card; POST photo upload / join actions."""

    def _token(self, request, raw_token, action):
        if rate_limited(request, raw_token):
            return None, HttpResponse("Too many requests.", status=429)
        token = resolve_action_token(raw_token, action=action)
        if token is None:
            return None, _not_found(request)
        # Scope: link belongs to the host family of its party.
        if token.party_id and token.party.host_family_id != token.family_id:
            return None, _not_found(request)
        return token, None

    def get(self, request, raw_token):
        token, err = self._token(
            request, raw_token, VolunteerActionToken.Action.VIEW_INVITE)
        if err:
            return err
        record_use(token)
        context = _invite_context(token)
        if _wants_json(request):
            party, shift = context["party"], context["shift"]
            return JsonResponse({
                "program": context["program"].brand_name
                if context["program"] else None,
                "family": token.family.name,
                "date": str(party.date if party else shift.date),
                "shelter": shift.shelter.name if shift else None,
                "meals_needed": context["meals_needed"],
                "menu": context["menu"],
                "address": party.address if party else None,
                "join_requests": context["join_requests"],
                "expires_at": token.expires_at.isoformat(),
            })
        response = render(request, "core/party_invite.html", context)
        if request.GET.get("download"):
            response["Content-Disposition"] = \
                'attachment; filename="invite-card.html"'
        return response

    def post(self, request, raw_token, join_id=None, action=None):
        if action in ("accept", "decline"):
            return self._join_action(request, raw_token, join_id, action)
        return self._photo_upload(request, raw_token)

    def _photo_upload(self, request, raw_token):
        token, err = self._token(
            request, raw_token, VolunteerActionToken.Action.UPLOAD_PHOTOS)
        if err:
            return err
        image = request.FILES.get("image")
        consent = request.POST.get("consent_confirmed") in ("true", "on", "1")
        if image is None or not consent:
            detail = ("Choose a picture and confirm everyone pictured "
                      "consented.")
            if _wants_json(request):
                return JsonResponse({"detail": detail}, status=400)
            return redirect(f"/party/{raw_token}/?error=photo")
        photo = Photo.objects.create(
            uploaded_by=None, party=token.party,
            shift=(services.primary_of(token.shift)
                   if token.shift_id else
                   services.primary_of(token.party.shift)
                   if token.party_id and token.party.shift_id else None),
            image=image, caption=request.POST.get("caption", "")[:255],
            consent_confirmed=True)
        from . import feed

        feed.emit_photos(photo.shift, [photo],
                         actor_family=token.family, party=token.party)
        record_use(token)
        if _wants_json(request):
            return JsonResponse({"id": str(photo.id), "detail": "Uploaded."},
                                status=201)
        return redirect(f"/party/{raw_token}/?uploaded=1")

    def _join_action(self, request, raw_token, join_id, action):
        token, err = self._token(
            request, raw_token,
            VolunteerActionToken.Action.MANAGE_JOIN_REQUESTS)
        if err:
            return err
        if token.party_id is None:
            return _not_found(request)
        join = JoinRequest.objects.filter(
            pk=join_id, party=token.party).first()
        if join is None:  # wrong party: same generic 404, no enumeration
            return _not_found(request)
        try:
            services.respond_to_join_request(join, accept=action == "accept")
        except ValueError as exc:
            if _wants_json(request):
                return JsonResponse({"detail": str(exc)}, status=409)
            return redirect(f"/party/{raw_token}/?error=join")
        record_use(token)
        if _wants_json(request):
            return JsonResponse({"id": str(join.id), "status": join.status})
        return redirect(f"/party/{raw_token}/?join={join.status}")


class PartyActionLinksView(APIView):
    """GET/POST parties/{id}/action-links/ — host/coordinator/supervisor
    lists link metadata or creates a fresh link (URL returned once)."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def _party(self, request, party_id):
        party = get_object_or_404(
            CookingParty.objects.select_related("shift__shelter__program",
                                                "program"), pk=party_id)
        family = get_user_family(request.user)
        is_host = bool(family and family.id == party.host_family_id)
        is_coord = bool(party.shift_id and can_coordinate_shelter(
            request.user, party.shift.shelter))
        if not (is_host or is_coord):
            return None, Response(
                {"detail": "Only the host or an organizer can "
                           "manage action links."}, status=403)
        return party, None

    def get(self, request, party_id):
        party, err = self._party(request, party_id)
        if err:
            return err
        return Response([{
            "id": str(t.id), "family_id": str(t.family_id),
            "actions": t.actions, "expires_at": t.expires_at,
            "revoked_at": t.revoked_at, "use_count": t.use_count,
            "last_used_at": t.last_used_at,
        } for t in party.action_tokens.all()])

    def post(self, request, party_id):
        party, err = self._party(request, party_id)
        if err:
            return err
        actions = request.data.get("actions") or None
        if actions and not set(actions) <= set(
                VolunteerActionToken.Action.values):
            return Response({"detail": "Unknown action."}, status=400)
        token, _, url = create_action_link(
            party.host_family, party=party, actions=actions,
            created_by=request.user)
        return Response({"id": str(token.id), "url": url,
                         "actions": token.actions,
                         "expires_at": token.expires_at}, status=201)


class ActionLinkRevokeView(APIView):
    """POST action-links/{id}/revoke/ — host/coordinator/supervisor."""

    serializer_class = ShiftSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, token_id):
        from django.utils import timezone

        token = get_object_or_404(
            VolunteerActionToken.objects.select_related(
                "party__shift__shelter", "shift__shelter"), pk=token_id)
        family = get_user_family(request.user)
        is_host = bool(family and family.id == token.family_id)
        shelter = (token.party.shift.shelter if token.party_id
                   and token.party.shift_id else
                   token.shift.shelter if token.shift_id else None)
        is_coord = bool(shelter and can_coordinate_shelter(request.user, shelter))
        if not (is_host or is_coord):
            raise Http404("Action link not found.")
        if token.revoked_at is None:
            token.revoked_at = timezone.now()
            token.save(update_fields=["revoked_at", "updated_at"])
        return Response({"id": str(token.id), "revoked_at": token.revoked_at})
