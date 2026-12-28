"""Volunteer hours: a person submits them, a coordinator approves them."""
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family, is_coordinator

from .models import FamilyMember, VolunteerHours


class VolunteerHoursSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source="member.name", read_only=True)

    class Meta:
        model = VolunteerHours
        fields = ["id", "member", "member_name", "date", "hours",
                  "description", "status"]
        read_only_fields = ["status"]

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Date can't be in the future.")
        return value


def can_review(user, family):
    """Coordinators of the family's program, never for their own family."""
    own = get_user_family(user)
    if own is not None and own.pk == family.pk:
        return False
    if user.is_staff or user.is_superuser:
        return True
    return any(is_coordinator(user, program=m.program)
               for m in family.program_memberships.all())


class VolunteerHoursView(APIView):
    """GET: my family's entries. POST: submit hours."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        rows = VolunteerHours.objects.filter(
            member__family=family).select_related("member") if family else []
        return Response(VolunteerHoursSerializer(rows, many=True).data)

    def post(self, request):
        serializer = VolunteerHoursSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        member = serializer.validated_data["member"]
        family = get_user_family(request.user)
        if family is None or member.family_id != family.pk:
            raise PermissionDenied("That person is not in your family.")
        me = FamilyMember.objects.filter(user=request.user).first()
        if me is None or me.pk != member.pk:
            if not member.is_minor or (me is not None and me.is_minor):
                raise PermissionDenied(
                    "You can only add hours for yourself, or for a child "
                    "if you are an adult.")
        entry = serializer.validated_data
        duplicate = VolunteerHours.objects.filter(
            member=member, date=entry["date"],
            description__iexact=entry["description"],
        ).exclude(status=VolunteerHours.Status.REJECTED)
        if duplicate.exists():
            raise ValidationError(
                {"detail": "These hours were already added."})
        serializer.save()
        return Response(serializer.data, status=201)


class PendingVolunteerHoursView(APIView):
    """GET: entries waiting for this coordinator."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = VolunteerHours.objects.filter(
            status=VolunteerHours.Status.PENDING
        ).select_related("member__family")
        rows = [r for r in rows if can_review(request.user, r.member.family)]
        return Response(VolunteerHoursSerializer(rows, many=True).data)


class ReviewVolunteerHoursView(APIView):
    """POST: approve or reject one pending entry."""
    permission_classes = [IsAuthenticated]
    decision = None

    def post(self, request, entry_id):
        entry = get_object_or_404(VolunteerHours, pk=entry_id)
        if not can_review(request.user, entry.member.family):
            raise PermissionDenied("You can't review this entry.")
        if entry.status != VolunteerHours.Status.PENDING:
            raise ValidationError("This entry was already reviewed.")
        entry.status = self.decision
        entry.reviewed_by = request.user
        entry.reviewed_at = timezone.now()
        entry.save()
        return Response(VolunteerHoursSerializer(entry).data)
