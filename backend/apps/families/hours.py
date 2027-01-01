"""Volunteer hours. Signup attendance is the source of truth; manual entries
(other service) need a coordinator. Children's names never leave their family.
"""
import logging
import re
import uuid

from django.db import transaction
from django.db.models import Q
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
from apps.programs.access import user_blocked
from apps.shelters.models import Shelter
from apps.shifts.models import Shift
from apps.shifts.services import organizer_recipients, primary_of, slot_family

from .models import FamilyMember, VolunteerHours, VolunteerHoursChange

logger = logging.getLogger(__name__)
PAGE = 25
APPROVED = VolunteerHours.Status.APPROVED
PENDING = VolunteerHours.Status.PENDING
REJECTED = VolunteerHours.Status.REJECTED


def clean_text(value):
    """One line of plain text: no control or direction characters."""
    value = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", value)
    value = re.sub(r"[\x00-\x1f\x7f<>]", " ", value)
    return " ".join(value.split())


def page_of(rows, request, keep=None):
    """A slice of rows (optionally filtered) plus where the next one starts."""
    try:
        offset = max(int(request.query_params.get("offset", 0)), 0)
    except ValueError:
        raise ValidationError(
            {"detail": "offset must be a whole number."}) from None
    found = []
    for row in rows:
        if keep is None or keep(row):
            found.append(row)
            if len(found) > offset + PAGE:
                break
    more = len(found) > offset + PAGE
    return found[offset:offset + PAGE], offset + PAGE if more else None


def year_of(request):
    value = request.query_params.get("year") or str(timezone.localdate().year)
    if not re.fullmatch(r"20\d\d", value):
        raise ValidationError({"detail": "year must look like 2026."})
    return int(value)


def me_in(user, family):
    return FamilyMember.objects.filter(user=user, family=family).first()


def can_write(user, member):
    """Manual entries: yourself, or a child if you are an adult."""
    family = get_user_family(user)
    if family is None or member.family_id != family.pk:
        return False
    me = me_in(user, family)
    if me is not None and me.pk == member.pk:
        return True
    return member.is_minor and not (me is not None and me.is_minor)


def can_attend(user, member):
    """Attendance: any adult in the family; a child only for themselves."""
    family = get_user_family(user)
    if family is None or member.family_id != family.pk:
        return False
    me = me_in(user, family)
    return me is None or not me.is_minor or me.pk == member.pk


def is_host(user, shift):
    """An adult of the family hosting this Signup."""
    family = get_user_family(user)
    cook = slot_family(shift, "cook") if family else None
    if cook is None or cook.pk != family.pk:
        return False
    me = me_in(user, family)
    return me is None or not me.is_minor


def can_review(user, family):
    """Coordinators of the family's program, never for their own family."""
    own = get_user_family(user)
    if own is not None and own.pk == family.pk:
        return False
    if user.is_staff or user.is_superuser:
        return True
    return any(is_coordinator(user, program=m.program)
               for m in family.program_memberships.all())


def ensure_not_blocked(family, user=None):
    for membership in family.program_memberships.all():
        if user_blocked(membership.program, user, family):
            raise PermissionDenied(
                "Volunteer hours are blocked for this family. "
                "Please contact an organizer.")


def log_change(entry, user, old_hours, old_status, reason=""):
    VolunteerHoursChange.objects.create(
        entry=entry, changed_by=user, old_hours=old_hours,
        new_hours=entry.hours, old_status=old_status,
        new_status=entry.status, reason=reason)


class VolunteerHoursSerializer(serializers.ModelSerializer):
    member_name = serializers.SerializerMethodField()

    class Meta:
        model = VolunteerHours
        fields = ["id", "member", "member_name", "date", "hours",
                  "description", "status", "shift", "service_record"]
        read_only_fields = ["status", "shift", "service_record"]

    def get_member_name(self, entry):
        if self.context.get("for_coordinator") and entry.member.is_minor:
            return f"A child in the {entry.member.family.name} family"
        return entry.member.name

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Date can't be in the future.")
        return value

    def validate_description(self, value):
        value = clean_text(value)
        if not value:
            raise serializers.ValidationError("Say what you did.")
        return value


def check_not_duplicate(values, ignore=None):
    same_day = VolunteerHours.objects.filter(
        member=values["member"], date=values["date"])
    if same_day.filter(Q(shift__isnull=False) | Q(service_record__isnull=False), status=APPROVED).exists():
        raise ValidationError(
            {"detail": "A Signup already counts hours for that day."})
    rows = same_day.filter(
        description__iexact=values["description"]).exclude(status=REJECTED)
    if ignore is not None:
        rows = rows.exclude(pk=ignore.pk)
    if rows.exists():
        raise ValidationError({"detail": "These hours were already added."})


def alert(user, program, entry, key, title, body):
    """In-app and push only (never WhatsApp)."""
    row, created = AppNotification.objects.get_or_create(
        dedupe_key=key, defaults={
            "recipient_user": user, "recipient_phone": user.phone or "",
            "program": program, "kind": "volunteer_hours", "title": title,
            "body": body,
            "deep_link": {"route": "volunteer_hours", "params": {}},
            "reference_type": "volunteer_hours",
            "reference_id": str(entry.pk)})
    if created:
        try:
            send_push(row)
        except Exception:  # an alert must never block the change
            logger.exception("volunteer hours push failed")


def notify_reviewers(entry):
    family = entry.member.family
    users = {}
    for membership in family.program_memberships.all():
        program = membership.program
        for user in organizer_recipients(
                program, Shelter.objects.filter(program=program)):
            users[user.pk] = (user, program)
    for user, program in users.values():
        if can_review(user, family):
            alert(user, program, entry, f"volunteer_hours:{entry.pk}:{user.pk}",
                  "Hours to review",
                  "New volunteer hours are waiting for your review.")


def notify_family(entry, change_key):
    family = entry.member.family
    membership = family.program_memberships.first()
    for member in family.members.exclude(user=None).select_related("user"):
        if not member.is_minor or member.pk == entry.member_id:
            alert(member.user, membership.program if membership else None,
                  entry, f"volunteer_hours_adjusted:{change_key}:{member.pk}",
                  "Volunteer hours changed",
                  "A coordinator changed hours for your family.")


class VolunteerHoursView(APIView):
    """GET: my family's manual entries and who I may add. POST: submit."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response({"results": [], "next_offset": None,
                             "members": []})
        rows, after = page_of(VolunteerHours.objects.filter(
            member__family=family, shift__isnull=True, service_record__isnull=True,
        ).select_related("member"), request)
        return Response({
            "results": VolunteerHoursSerializer(rows, many=True).data,
            "next_offset": after,
            "members": [{"id": m.pk, "name": m.name}
                        for m in family.members.all()
                        if can_write(request.user, m)]})

    @transaction.atomic
    def post(self, request):
        serializer = VolunteerHoursSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        member = serializer.validated_data["member"]
        if not can_write(request.user, member):
            raise PermissionDenied(
                "You can only add hours for yourself, or for a child "
                "in your family if you are an adult.")
        ensure_not_blocked(member.family, request.user)
        FamilyMember.objects.select_for_update().get(pk=member.pk)
        check_not_duplicate(serializer.validated_data)
        notify_reviewers(serializer.save())
        return Response(serializer.data, status=201)


class VolunteerHoursEntryView(APIView):
    """PATCH: edit a pending manual entry. DELETE: withdraw it."""
    permission_classes = [IsAuthenticated]

    def get_entry(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours.objects.select_for_update(),
            pk=entry_id, shift__isnull=True, service_record__isnull=True)
        if not can_write(request.user, entry.member):
            raise PermissionDenied("You can't change this entry.")
        if entry.status != PENDING:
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
        if not can_write(request.user, values["member"]):
            raise PermissionDenied("You can't add hours for that person.")
        ensure_not_blocked(entry.member.family, request.user)
        check_not_duplicate(values, ignore=entry)
        serializer.save()
        return Response(serializer.data)

    @transaction.atomic
    def delete(self, request, entry_id):
        self.get_entry(request, entry_id).delete()
        return Response(status=204)


class PendingVolunteerHoursView(APIView):
    """GET: manual entries waiting for this coordinator."""
    permission_classes = [IsAuthenticated]
    status = PENDING
    signup = False

    def get(self, request):
        rows = VolunteerHours.objects.filter(
            status__in=[self.status] if not self.signup
            else [APPROVED, REJECTED],
        )
        from apps.core.test_families import show_test_data

        if not show_test_data(request):
            rows = rows.exclude(member__family__is_demo=True)
        rows = rows.filter(
            Q(shift__isnull=False) | Q(service_record__isnull=False)
            if self.signup else
            Q(shift__isnull=True, service_record__isnull=True)
        ).select_related("member__family")
        allowed = {}

        def keep(row):
            family = row.member.family
            if family.pk not in allowed:
                allowed[family.pk] = can_review(request.user, family)
            return allowed[family.pk]

        rows, after = page_of(rows.iterator(chunk_size=200), request, keep)
        return Response({
            "results": VolunteerHoursSerializer(
                rows, many=True, context={"for_coordinator": True}).data,
            "next_offset": after})


class AdjustableHoursView(PendingVolunteerHoursView):
    """GET: Signup hours this coordinator may change."""
    signup = True


class ReviewVolunteerHoursView(APIView):
    """POST: approve or reject one pending manual entry."""
    permission_classes = [IsAuthenticated]
    decision = None

    @transaction.atomic
    def post(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours.objects.select_for_update(),
            pk=entry_id, shift__isnull=True, service_record__isnull=True)
        if not can_review(request.user, entry.member.family):
            raise PermissionDenied("You can't review this entry.")
        if entry.status != PENDING:
            raise ValidationError(
                {"detail": "This entry was already reviewed."})
        if self.decision == APPROVED:
            ensure_not_blocked(entry.member.family)
            check_not_duplicate(
                {"member": entry.member, "date": entry.date,
                 "description": entry.description}, ignore=entry)
        entry.status = self.decision
        entry.reviewed_by = request.user
        entry.reviewed_at = timezone.now()
        entry.save()
        log_change(entry, request.user, entry.hours, PENDING)
        return Response(VolunteerHoursSerializer(
            entry, context={"for_coordinator": True}).data)


class AdjustHoursView(APIView):
    """POST {hours, reason}: a coordinator changes Signup hours."""
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours.objects.select_for_update(),
            pk=entry_id)
        if not (entry.shift_id or entry.service_record_id):
            raise ValidationError({"detail": "Only Signup or past service hours can be adjusted."})
        if not can_review(request.user, entry.member.family):
            raise PermissionDenied("You can't change this entry.")
        reason = clean_text(str(request.data.get("reason") or ""))[:200]
        if not reason:
            raise ValidationError({"detail": "Give a reason for the change."})
        old = entry.hours
        serializer = VolunteerHoursSerializer(
            entry, data={"hours": request.data.get("hours")}, partial=True,
            context={"for_coordinator": True})
        serializer.is_valid(raise_exception=True)
        serializer.save(reviewed_by=request.user, reviewed_at=timezone.now())
        log_change(entry, request.user, old, entry.status, reason)
        notify_family(entry, entry.changes.count())
        return Response(serializer.data)


class SignupHoursView(APIView):
    """GET: attendance for my family's Signups (one, or one year)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        family = get_user_family(request.user)
        if family is None:
            return Response({"results": [], "next_offset": None})
        mine = VolunteerHours.objects.filter(member__family=family).filter(Q(shift__isnull=False) | Q(service_record__isnull=False))
        wanted = request.query_params.get("shift")
        if wanted:
            try:
                shift = Shift.objects.filter(pk=uuid.UUID(wanted)).first()
            except ValueError:
                shift = None
            mine = mine.filter(shift=primary_of(shift)) if shift else mine.none()
        else:
            mine = mine.filter(date__year=year_of(request))
        keys = []
        for shift_id, record_id in mine.order_by("-date").values_list(
                "shift", "service_record"):
            key = shift_id or record_id
            if key not in keys:
                keys.append(key)
        ids, after = page_of(keys, request)
        signups, hosting = {}, {}
        rows = VolunteerHours.objects.filter(
            Q(shift__in=ids) | Q(service_record__in=ids)).select_related(
            "member", "shift__shelter", "service_record__shelter"
        ).order_by("-date", "member__name")
        from apps.core.test_families import show_test_data

        show_test = show_test_data(request)
        for row in rows:
            own = row.member.family_id == family.pk
            if (not own and not show_test
                    and row.member.family.is_demo):
                continue
            key = row.shift_id or row.service_record_id
            if key not in hosting:
                hosting[key] = bool(row.shift_id) and is_host(
                    request.user, row.shift)
            host = hosting[key]
            name = row.member.name
            if not own and row.member.is_minor:
                if not host:
                    continue
                # The host can uncheck a child without seeing the name.
                name = f"A child in the {row.member.family.name} family"
            shelter = (row.shift.shelter if row.shift_id else
                       row.service_record.shelter)
            signup = signups.setdefault(key, {
                "shift": key, "date": row.date,
                "shelter": shelter.name if shelter else "Past service",
                "people": []})
            signup["people"].append({
                "entry": row.pk, "name": name,
                "hours": row.hours, "attended": row.status == APPROVED,
                "can_change": host or can_attend(request.user, row.member)})
        return Response({
            "results": [signups[i] for i in ids if i in signups],
            "next_offset": after})


class AttendanceView(APIView):
    """POST {attended}: check or uncheck a person in your own family."""
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, entry_id):
        entry = get_object_or_404(
            VolunteerHours.objects.select_for_update(), pk=entry_id)
        if not (entry.shift_id or entry.service_record_id):
            raise ValidationError(
                {"detail": "Only Signup or past service attendance can change."})
        family = entry.member.family
        own = can_attend(request.user, entry.member)
        if not (own or (entry.shift_id and is_host(request.user, entry.shift))
                or can_review(request.user, family)):
            raise PermissionDenied("You can't change this person.")
        attended = serializers.BooleanField().run_validation(
            request.data.get("attended"))
        if attended:
            ensure_not_blocked(family, request.user if own else None)
        old = entry.status
        entry.status = APPROVED if attended else REJECTED
        if entry.status != old:
            entry.save(update_fields=["status", "updated_at"])
            log_change(entry, request.user, entry.hours, old)
        return Response(VolunteerHoursSerializer(
            entry, context={"for_coordinator": not own}).data)


class HoursReportView(APIView):
    """GET ?year=: counted hours for each person in my family."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        year = year_of(request)
        family = get_user_family(request.user)
        people = []
        members = family.members.all() if family else []
        counted = VolunteerHours.objects.filter(
            member__family=family, status=APPROVED) if family else (
                VolunteerHours.objects.none())
        for member in members:
            if not can_attend(request.user, member):
                continue
            rows = member.volunteer_hours.filter(
                date__year=year, status=APPROVED).order_by("date")
            entries = [{"date": r.date, "hours": r.hours,
                        "description": r.description,
                        "source": "Signup" if r.shift_id else "Past service" if r.service_record_id else "Other service"}
                       for r in rows]
            people.append({
                "member": member.pk, "name": member.name,
                "total": sum((r["hours"] for r in entries), 0),
                "all_time": sum((r.hours for r in counted.filter(
                    member=member)), 0),
                "entries": entries})
        return Response({
            "year": year, "people": people,
            "family_total": sum(
                (r.hours for r in counted.filter(date__year=year)), 0),
            "family_all_time": sum((r.hours for r in counted), 0)})
