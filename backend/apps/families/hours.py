"""Volunteer hours: a person submits them, a coordinator approves them."""
import logging
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.communications.app_notifications import send_push
from apps.communications.models import AppNotification
from apps.core.permissions import get_user_family, is_coordinator
from apps.shelters.models import Shelter
from apps.shifts.services import organizer_recipients

from .models import FamilyMember, VolunteerHours

logger = logging.getLogger(__name__)


class VolunteerHoursSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source="member.name", read_only=True)

    class Meta:
        model = VolunteerHours
        fields = ["id", "member", "member_name", "date", "hours",
                  "description", "status", "shift"]
        read_only_fields = ["status", "shift"]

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
        check_can_write(request.user, serializer.validated_data["member"])
        check_not_duplicate(serializer.validated_data)
        notify_reviewers(serializer.save())
        return Response(serializer.data, status=201)


def notify_reviewers(entry):
    """In-app and push alert for coordinators (never WhatsApp)."""
    family = entry.member.family
    users = {}
    for membership in family.program_memberships.all():
        program = membership.program
        for user in organizer_recipients(
                program, Shelter.objects.filter(program=program)):
            users[user.pk] = (user, program)
    for user, program in users.values():
        if not can_review(user, family):
            continue
        row, created = AppNotification.objects.get_or_create(
            dedupe_key=f"volunteer_hours:{entry.pk}:{user.pk}",
            defaults={
                "recipient_user": user,
                "recipient_phone": user.phone or "",
                "program": program,
                "kind": "volunteer_hours",
                "title": "Hours to review",
                "body": "New volunteer hours are waiting for your review.",
                "deep_link": {"route": "volunteer_hours", "params": {}},
                "reference_type": "volunteer_hours",
                "reference_id": str(entry.pk),
            })
        if created:
            try:
                send_push(row)
            except Exception:  # an alert must never block the entry
                logger.exception("volunteer hours push failed")


def check_can_write(user, member):
    """Yourself, or a child in your family if you are an adult."""
    family = get_user_family(user)
    if family is None or member.family_id != family.pk:
        raise PermissionDenied("That person is not in your family.")
    me = FamilyMember.objects.filter(user=user, family=family).first()
    if me is None or me.pk != member.pk:
        if not member.is_minor or (me is not None and me.is_minor):
            raise PermissionDenied(
                "You can only add hours for yourself, or for a child "
                "if you are an adult.")


def check_not_duplicate(values, ignore=None):
    rows = VolunteerHours.objects.filter(
        member=values["member"], date=values["date"],
        description__iexact=values["description"],
    ).exclude(status=VolunteerHours.Status.REJECTED)
    if ignore is not None:
        rows = rows.exclude(pk=ignore.pk)
    if rows.exists():
        raise ValidationError({"detail": "These hours were already added."})
    if VolunteerHours.objects.filter(
            member=values["member"], date=values["date"],
            shift__isnull=False,
            status=VolunteerHours.Status.APPROVED).exists():
        raise ValidationError(
            {"detail": "A Signup already counts hours for that day."})


class SignupHoursView(APIView):
    """GET: who counts as attending on my family's past Signups."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response([])
        since = timezone.localdate() - timedelta(days=365)
        mine = VolunteerHours.objects.filter(
            member__family=family, shift__isnull=False, date__gte=since)
        rows = VolunteerHours.objects.filter(
            shift__in=mine.values("shift")
        ).select_related("member", "shift__shelter").order_by(
            "-date", "shift", "member__name")
        signups = {}
        for row in rows:
            # Children are only ever shown to their own family.
            if row.member.family_id != family.pk and row.member.is_minor:
                continue
            signup = signups.setdefault(row.shift_id, {
                "shift": row.shift_id, "date": row.date,
                "shelter": row.shift.shelter.name, "people": []})
            signup["people"].append({
                "entry": row.pk, "name": row.member.name,
                "hours": row.hours,
                "attended": row.status == VolunteerHours.Status.APPROVED})
        return Response(list(signups.values()))


class AttendanceView(APIView):
    """POST {attended}: check or uncheck one person on a Signup."""
    permission_classes = [IsAuthenticated]

    def post(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours, pk=entry_id, shift__isnull=False)
        family = get_user_family(request.user)
        own = family is not None and entry.member.family_id == family.pk
        same_signup = family is not None and VolunteerHours.objects.filter(
            shift=entry.shift, member__family=family).exists()
        if not own and (entry.member.is_minor or not (
                same_signup or can_review(request.user, entry.member.family))):
            raise PermissionDenied("You can't change this person.")
        attended = serializers.BooleanField().run_validation(
            request.data.get("attended"))
        entry.status = (VolunteerHours.Status.APPROVED if attended
                        else VolunteerHours.Status.REJECTED)
        entry.reviewed_by = request.user
        entry.reviewed_at = timezone.now()
        entry.save()
        return Response(VolunteerHoursSerializer(entry).data)


class AdjustableHoursView(APIView):
    """GET: recent Signup hours this organizer may change."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        since = timezone.localdate() - timedelta(days=90)
        rows = VolunteerHours.objects.filter(
            shift__isnull=False, date__gte=since,
        ).select_related("member__family")
        rows = [r for r in rows if can_review(request.user, r.member.family)]
        return Response(VolunteerHoursSerializer(rows, many=True).data)


class AdjustHoursView(APIView):
    """POST: an organizer changes the hours of a Signup entry."""
    permission_classes = [IsAuthenticated]

    def post(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours, pk=entry_id, shift__isnull=False)
        if not can_review(request.user, entry.member.family):
            raise PermissionDenied("You can't change this entry.")
        serializer = VolunteerHoursSerializer(
            entry, data={"hours": request.data.get("hours")}, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(reviewed_by=request.user,
                        reviewed_at=timezone.now())
        return Response(serializer.data)


class VolunteerHoursEntryView(APIView):
    """PATCH: edit a pending entry. DELETE: withdraw it."""
    permission_classes = [IsAuthenticated]

    def get_entry(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours.objects.select_for_update(), pk=entry_id)
        check_can_write(request.user, entry.member)
        if entry.status != VolunteerHours.Status.PENDING:
            raise ValidationError(
                {"detail": "Only pending entries can be changed."})
        return entry

    @transaction.atomic
    def patch(self, request, entry_id):
        entry = self.get_entry(request, entry_id)
        serializer = VolunteerHoursSerializer(
            entry, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = {
            field: serializer.validated_data.get(field, getattr(entry, field))
            for field in ["member", "date", "description"]}
        check_can_write(request.user, values["member"])
        check_not_duplicate(values, ignore=entry)
        serializer.save()
        return Response(serializer.data)

    @transaction.atomic
    def delete(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours.objects.select_for_update(), pk=entry_id)
        check_can_write(request.user, entry.member)
        if entry.status != VolunteerHours.Status.PENDING:
            raise ValidationError(
                {"detail": "This entry can no longer be removed."})
        entry.delete()
        return Response(status=204)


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
