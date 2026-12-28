"""API for searching/requesting to join an existing family.

Thin views over join_requests.py. Every response is phone-free:
search shows family name/adult first names, the approver sees
the requester's name and headcount, the requester sees status.
"""
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family

from .join_requests import (
    JoinRequestError,
    approver_payload,
    create_join_request,
    decide_join_request,
    expire_stale_join_requests,
    requester_payload,
    search_families,
    withdraw_join_request,
)
from .models import FamilyJoinRequest


def _error(exc):
    return Response({"detail": exc.detail, "code": exc.code},
                    status=exc.status)


class FamilySearchView(APIView):
    """GET families/search/?q= -- find your family by name.

    Signed-in only. No phone/address/email/minor names in results,
    and a phone-like query matches nothing.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            results = search_families(request.user,
                                      request.query_params.get("q", ""))
        except JoinRequestError as exc:
            return _error(exc)
        return Response({"results": results})


class FamilyJoinRequestCreateView(APIView):
    """POST families/join-requests/ {family_id, relationship?,
    message?} -- ask to join; adult members get a WhatsApp
    approve/decline and an in-app card."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        family_id = request.data.get("family_id")
        if not family_id:
            return Response(
                {"detail": "Pick your family from the search list "
                           "first.", "code": "family_required"},
                status=400)
        try:
            join_request = create_join_request(
                request.user, family_id,
                relationship=request.data.get("relationship", ""),
                message=request.data.get("message", ""))
        except JoinRequestError as exc:
            return _error(exc)
        return Response(requester_payload(join_request), status=201)


class MyFamilyJoinRequestsView(APIView):
    """GET families/join-requests/mine/ -- my requests, newest
    first, so the app can show waiting/approved/declined."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        expire_stale_join_requests(user=request.user)
        requests = (FamilyJoinRequest.objects
                    .filter(requester_user=request.user)
                    .select_related("target_family")[:10])
        return Response({"results": [requester_payload(r)
                                     for r in requests]})


class FamilyJoinRequestsForMeView(APIView):
    """GET families/me/join-requests/ -- pending requests to join
    my family, for an adult member to approve or decline in-app."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response({"results": []})
        member = getattr(request.user, "family_member", None)
        if member is None or member.family_id != family.id \
                or member.is_minor:
            return Response({"results": []})
        expire_stale_join_requests(target_family=family)
        requests = (FamilyJoinRequest.objects
                    .filter(target_family=family,
                            status=FamilyJoinRequest.Status.PENDING)
                    .select_related("target_family"))
        return Response({"results": [approver_payload(r)
                                     for r in requests]})


class FamilyJoinRequestActionView(APIView):
    """POST families/join-requests/{id}/approve|decline|withdraw/

    Approve/decline: an adult member of the target family (their
    login is linked to their member record). Withdraw: the
    requester. WhatsApp taps land in communications/inbound.py and
    call the same service.
    """

    permission_classes = [IsAuthenticated]
    action = None

    def post(self, request, request_id):
        join_request = get_object_or_404(
            FamilyJoinRequest.objects.select_related(
                "target_family", "requester_user"),
            pk=request_id)
        try:
            if self.action == "withdraw":
                join_request = withdraw_join_request(
                    join_request, request.user)
                return Response(requester_payload(join_request))
            member = getattr(request.user, "family_member", None)
            join_request, merge_counts = decide_join_request(
                join_request, member,
                approve=self.action == "approve",
                via=FamilyJoinRequest.DecidedVia.APP,
                mark_minor=bool(request.data.get("mark_minor")))
        except JoinRequestError as exc:
            return _error(exc)
        payload = approver_payload(join_request)
        payload["merged"] = bool(merge_counts)
        if merge_counts:
            payload["merge"] = merge_counts
        return Response(payload)
