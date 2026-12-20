from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.communications.providers import send_whatsapp
from apps.core.permissions import get_user_family
from apps.core.utils import normalize_phone

from .models import Consent, FamilyMember
from .serializers import ConsentSerializer, FamilyMemberSerializer, FamilySerializer


def _own_family_or_404(request):
    fam = get_user_family(request.user)
    if fam is None:
        return None
    return fam


class FamilyCreateView(APIView):
    serializer_class = FamilySerializer  # for OpenAPI schema
    """POST families/ — register your family (optional but recommended)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if get_user_family(request.user) is not None:
            return Response({"detail": "You already belong to a family. "
                                       "Use GET/PATCH families/me/."}, status=400)
        serializer = FamilySerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        family = serializer.save(created_by=request.user)
        # The creator becomes the primary member, phone already OTP-verified.
        FamilyMember.objects.create(
            family=family, user=request.user,
            name=request.data.get("primary_name") or request.user.name or "Primary member",
            relationship=FamilyMember.Relationship.SELF, phone=request.user.phone,
            phone_verified=True, is_primary=True)
        return Response(FamilySerializer(family, context={"request": request}).data,
                        status=status.HTTP_201_CREATED)


class MyFamilyView(APIView):
    serializer_class = FamilySerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        fam = _own_family_or_404(request)
        if fam is None:
            return Response({"detail": "No family yet. POST families/ to register, "
                                       "or continue solo and join a cooking party."},
                            status=404)
        return Response(FamilySerializer(fam, context={"request": request}).data)

    def patch(self, request):
        fam = _own_family_or_404(request)
        if fam is None:
            return Response({"detail": "No family yet."}, status=404)
        serializer = FamilySerializer(fam, data=request.data, partial=True,
                                      context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class FamilyMemberListCreateView(APIView):
    serializer_class = FamilyMemberSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request):
        fam = _own_family_or_404(request)
        if fam is None:
            return Response({"detail": "Register your family first."}, status=404)
        data = dict(request.data)
        if data.get("phone"):
            data["phone"] = normalize_phone(data["phone"])
        serializer = FamilyMemberSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        member = serializer.save(family=fam)
        self._save_consents(member, request.data.get("consents"))
        return Response(FamilyMemberSerializer(member).data, status=201)

    @staticmethod
    def _save_consents(member, consents):
        # Minors: birthday/social/photo consent is never switched on via API
        # without a guardian; keep them off regardless of payload.
        if not isinstance(consents, dict):
            return
        for kind, granted in consents.items():
            if kind in Consent.Kind.values:
                Consent.objects.update_or_create(
                    member=member, kind=kind,
                    defaults={"granted": bool(granted) and not member.is_minor})


class FamilyMemberDetailView(APIView):
    serializer_class = FamilyMemberSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def _member(self, request, member_id):
        fam = _own_family_or_404(request)
        if fam is None:
            return None
        return get_object_or_404(FamilyMember, pk=member_id, family=fam)

    def patch(self, request, member_id):
        member = self._member(request, member_id)
        if member is None:
            return Response({"detail": "No family yet."}, status=404)
        data = dict(request.data)
        if data.get("phone"):
            data["phone"] = normalize_phone(data["phone"])
            if data["phone"] != member.phone:
                member.phone_verified = False
        serializer = FamilyMemberSerializer(member, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        FamilyMemberListCreateView._save_consents(member, request.data.get("consents"))
        member.refresh_from_db()
        return Response(FamilyMemberSerializer(member).data)

    def delete(self, request, member_id):
        member = self._member(request, member_id)
        if member is None:
            return Response({"detail": "No family yet."}, status=404)
        if member.is_primary:
            return Response({"detail": "The primary member cannot be removed."}, status=400)
        member.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class FamilyMemberInviteView(APIView):
    serializer_class = FamilyMemberSerializer  # for OpenAPI schema
    """Invite an adult member to verify their own phone via WhatsApp OTP."""

    permission_classes = [IsAuthenticated]

    def post(self, request, member_id):
        fam = _own_family_or_404(request)
        if fam is None:
            return Response({"detail": "No family yet."}, status=404)
        member = get_object_or_404(FamilyMember, pk=member_id, family=fam)
        if member.is_minor:
            return Response({"detail": "Minors do not get their own login."}, status=400)
        if not member.phone:
            return Response({"detail": "Add this member's mobile number first."}, status=400)
        send_whatsapp(
            member.phone, settings.WHATSAPP_FAMILY_INVITE_TEMPLATE,
            body=f"Namaste {member.name}! {fam.name} added you on the Annalakshmi app. "
                 f"Sign in with this mobile number to verify: {settings.PUBLIC_SIGNUP_URL}",
            reference_type="family_member", reference_id=member.id)
        return Response({"detail": "WhatsApp invite sent. They verify their own phone "
                                   "with a one-time code when they sign in."})


class MemberConsentView(APIView):
    serializer_class = ConsentSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request, member_id):
        fam = _own_family_or_404(request)
        if fam is None:
            return Response({"detail": "No family yet."}, status=404)
        member = get_object_or_404(FamilyMember, pk=member_id, family=fam)
        FamilyMemberListCreateView._save_consents(member, request.data)
        return Response(ConsentSerializer(member.consents.all(), many=True).data)
