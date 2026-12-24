"""Supervisor-only program endpoints: volunteer CSV upload, volunteer
edit/remove, program roster, per-volunteer history, channel tests.

All use manage-scope program resolution: another program (or a program
where the caller is merely coordinator/volunteer) returns 404, so
channel config and volunteer management stay invisible to non-supervisors.
"""
from datetime import date as date_cls

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.core.utils import normalize_phone
from apps.families.models import FamilyMember
from apps.shelters.models import Shelter

from . import services
from .models import DuplicatePhoneReview, ProgramMembership
from .serializers import (
    DuplicatePhoneReviewSerializer,
    ProgramMembershipSerializer,
    WhatsAppSendBatchSerializer,
)
from .views import _program_or_404

EDITABLE_FIELDS = {"name", "city", "area", "contact_email",
                   "preferred_shelter_id", "primary_name", "primary_phone"}


def _rows_from_request(request):
    upload = request.FILES.get("file")
    if upload:
        return services.parse_volunteer_rows(file_obj=upload)
    if isinstance(request.data.get("rows"), list):
        return services.parse_volunteer_rows(rows=request.data["rows"])
    if isinstance(request.data.get("csv"), str):
        import io

        return services.parse_volunteer_rows(
            file_obj=io.StringIO(request.data["csv"]))
    return None


class VolunteerImportView(APIView):
    """POST programs/{slug}/volunteers/import/preview|confirm/

    Multipart CSV `file`, JSON {rows:[...]}, or JSON {csv:"..."}.
    Preview writes nothing; confirm creates phone-only
    family/membership, queues duplicate phones for merge review, and
    reports created/queued/errors. Supervisor only.

    WhatsApp opt-in attestation: per-row `whatsapp_opt_in_basis`
    column, or a confirm/preview-level `whatsapp_opt_in_basis`
    covering every row (the easy/default path for existing-volunteer
    uploads — preview returns a suggested basis to pre-fill; the
    supervisor is recorded as attester with a timestamp). Rows with
    no basis stay opt-in `unknown` and receive no shift messages.
    `attest_whatsapp_opt_in: true` uses the standard basis text.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    action = None  # preview | confirm

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        rows = _rows_from_request(request)
        if rows is None:
            return Response(
                {"detail": "Upload a CSV as `file`, or send JSON "
                           "{rows: [...]} / {csv: \"...\"}. Columns: "
                           "name, phone, email?, shelter?."}, status=400)
        from apps.communications.optin import DEFAULT_ATTESTATION_BASIS

        default_basis = str(
            request.data.get("whatsapp_opt_in_basis")
            or request.data.get("opt_in_basis") or "").strip()
        if not default_basis and request.data.get("attest_whatsapp_opt_in"):
            default_basis = DEFAULT_ATTESTATION_BASIS
        if self.action == "preview":
            return Response(services.classify_volunteer_rows(
                program, rows, default_basis=default_basis))
        return Response(services.confirm_volunteer_rows(
            program, rows, request.user, default_basis=default_basis),
            status=201)


class ProgramMemberDetailView(APIView):
    """PATCH/DELETE programs/{slug}/members/{family_id}/ (supervisor).

    PATCH edits privacy-safe contact fields only. DELETE soft-removes
    the membership by default; ?hard=true (or {hard:true}) hard-deletes
    the family only when it has no history, else 409 with reasons.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def _family(self, request, slug, family_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        return program, membership.family, membership

    @extend_schema(operation_id="programs_member_retrieve")
    def get(self, request, slug, family_id):
        program, family, _ = self._family(request, slug, family_id)
        return Response(services.supervisor_family_payload(family, program))

    def patch(self, request, slug, family_id):
        program, family, _ = self._family(request, slug, family_id)
        unknown = set(request.data) - EDITABLE_FIELDS
        if unknown:
            return Response(
                {"detail": f"Fields not editable here: "
                           f"{sorted(unknown)}. Allowed: "
                           f"{sorted(EDITABLE_FIELDS)}."}, status=400)
        if "name" in request.data:
            from apps.core.utils import is_placeholder_family_name

            if is_placeholder_family_name(request.data["name"]):
                return Response(
                    {"detail": "Enter the family's real name, not "
                               "a placeholder."}, status=400)
        for field in ("name", "city", "area", "contact_email"):
            if field in request.data:
                setattr(family, field, str(request.data[field]).strip())
        if "preferred_shelter_id" in request.data:
            shelter_id = request.data["preferred_shelter_id"]
            family.preferred_shelter = get_object_or_404(
                Shelter, pk=shelter_id, program=program) if shelter_id else None
        primary = family.members.filter(is_primary=True).first() \
            or family.members.order_by("created_at").first()
        if primary is not None and "primary_name" in request.data:
            primary.name = str(request.data["primary_name"]).strip()
        if primary is not None and "primary_phone" in request.data:
            phone = normalize_phone(request.data["primary_phone"])
            if len(phone) < 11:
                return Response({"detail": "primary_phone is not valid."},
                                status=400)
            clash = FamilyMember.objects.filter(phone=phone).exclude(
                pk=primary.pk).exists()
            if clash:
                return Response(
                    {"detail": "That phone already belongs to another "
                               "volunteer family."}, status=409)
            primary.phone = phone
            primary.phone_verified = False
        family.save()
        if primary is not None:
            primary.save()
        return Response(services.supervisor_family_payload(family, program))

    def delete(self, request, slug, family_id):
        program, family, membership = self._family(request, slug, family_id)
        hard = str(request.query_params.get("hard", "")).lower() in (
            "true", "1", "yes") or bool(
            isinstance(request.data, dict) and request.data.get("hard"))
        if not hard:
            membership.status = ProgramMembership.Status.REMOVED
            membership.save(update_fields=["status", "updated_at"])
            return Response(status=204)
        blockers = services.family_history_blockers(family, program)
        if blockers:
            return Response(
                {"detail": "Cannot hard-delete this volunteer: "
                           + "; ".join(blockers)
                           + ". Soft-remove the membership instead.",
                 "blockers": blockers}, status=409)
        # No history: pending offers/waitlist/mappings cascade with the
        # family. The login user is kept (identity), just unlinked.
        family.delete()
        return Response(status=204)


def _organizer_member_payload(member, program=None):
    is_organizer = False
    if program is not None:
        from .models import ProgramSupervisor

        grants = ProgramSupervisor.objects.filter(
            program=program, is_active=True)
        is_organizer = bool(
            (member.user_id and grants.filter(
                user_id=member.user_id).exists())
            or (member.phone and grants.filter(
                user__phone=normalize_phone(member.phone)).exists()))
    return {
        "id": str(member.id), "name": member.name,
        "relationship": member.relationship, "phone": member.phone,
        "phone_verified": member.phone_verified,
        "is_primary": member.is_primary,
        "is_minor": member.is_minor,
        "is_minor_override": member.is_minor_override,
        "has_login": member.user_id is not None,
        "is_organizer": is_organizer,
        "profile_details_source": member.profile_details_source,
    }


def _validate_organizer_member(family, data, member=None):
    """Validate organizer family-member add/edit.

    Returns (cleaned, error_response). One number belongs to
    exactly one family: a number on another family or another
    login is refused (409), never silently merged by an
    organizer edit. A linked login member's phone is their
    identity and cannot be changed here. Children under 18
    carry no phone. The family keeps at least one number.
    """
    from apps.accounts.models import User
    from apps.core.utils import is_placeholder_person_name
    from apps.families.serializers import RELATIONSHIP_ALIASES

    allowed = {"name", "relationship", "phone", "is_primary",
               "is_minor_override"}
    unknown = set(data) - allowed
    if unknown:
        return None, Response(
            {"detail": f"Fields not editable here: "
                       f"{sorted(unknown)}. Allowed: "
                       f"{sorted(allowed)}.",
             "code": "unknown_fields"}, status=400)
    cleaned = {}
    if member is None or "name" in data:
        name = str(data.get("name") or "").strip()
        if not name or is_placeholder_person_name(name):
            return None, Response(
                {"detail": "Enter the family member's real name.",
                 "code": "name_required"}, status=400)
        cleaned["name"] = name[:120]
    if member is None or "relationship" in data:
        raw = str(data.get("relationship") or "other").strip().lower()
        relationship = RELATIONSHIP_ALIASES.get(raw)
        if relationship is None:
            return None, Response(
                {"detail": "Choose a relationship: Self, Spouse, "
                           "Child, Parent, Sibling, or Other.",
                 "code": "invalid_relationship"}, status=400)
        cleaned["relationship"] = relationship
    minor = data.get(
        "is_minor_override",
        getattr(member, "is_minor_override", None))
    if "is_minor_override" in data:
        if data["is_minor_override"] is not None and not isinstance(
                data["is_minor_override"], bool):
            return None, Response(
                {"detail": "Child under 18 must be true or false.",
                 "code": "invalid_is_minor"}, status=400)
        cleaned["is_minor_override"] = data["is_minor_override"]
    if minor and member is not None and member.user_id is not None:
        return None, Response(
            {"detail": "This member signs in with their own "
                       "number, so they cannot be marked as a "
                       "child under 18 here.",
             "code": "linked_member_cannot_be_minor"}, status=400)
    if member is None or "phone" in data:
        phone = normalize_phone(data.get("phone") or "")
        if phone and len(phone) < 11:
            return None, Response(
                {"detail": "Enter a valid mobile number, or "
                           "leave it blank.",
                 "code": "invalid_phone"}, status=400)
        if minor and phone:
            return None, Response(
                {"detail": "Children under 18 are kept private, "
                           "so no phone number is stored for them. "
                           "Clear the number or untick Child "
                           "under 18.",
                 "code": "minor_phone_not_allowed"}, status=400)
        if (member is not None and member.user_id is not None
                and phone != member.phone):
            return None, Response(
                {"detail": "This member signs in with that "
                           "number. Their number can only change "
                           "through the verified phone-change flow "
                           "when they sign in.",
                 "code": "use_phone_change"}, status=400)
        if phone:
            clash = FamilyMember.objects.filter(phone=phone)
            if member is not None:
                clash = clash.exclude(pk=member.pk)
            clash = clash.select_related("family").first()
            if clash is not None:
                if clash.family_id == family.id:
                    return None, Response(
                        {"detail": "That number is already on "
                                   "this family, for "
                                   f"{clash.name}. One number "
                                   "belongs to one family member.",
                         "code": "phone_already_in_family"},
                        status=409)
                return None, Response(
                    {"detail": "That number already belongs to "
                               "another volunteer family. One "
                               "number belongs to exactly one "
                               "family, so it was not added here. "
                               "Check the number, or use family "
                               "merge review if these are the "
                               "same family.",
                     "code": "phone_taken_by_volunteer"},
                    status=409)
            user = User.objects.filter(phone=phone).first()
            if user is not None and (
                    member is None or member.user_id != user.id):
                return None, Response(
                    {"detail": "That number already has an "
                               "Annalakshmi login. One number "
                               "belongs to exactly one family, so "
                               "it was not added here.",
                     "code": "phone_taken_by_user"}, status=409)
        cleaned["phone"] = phone
    if minor:
        # Child under 18: no phone stored, never primary contact.
        cleaned["phone"] = ""
        cleaned["is_primary"] = False
    # Family keeps at least one number after this change.
    phones = {m.id: m.phone for m in family.members.all()}
    if member is not None and "phone" in cleaned:
        phones[member.id] = cleaned["phone"]
    elif member is None and cleaned.get("phone"):
        phones["new"] = cleaned["phone"]
    if not any(phones.values()):
        return None, Response(
            {"detail": "A family must have at least one number. "
                       "Add a mobile number for this member or "
                       "another family member first.",
             "code": "family_needs_a_number"}, status=400)
    if "is_primary" in data:
        if not isinstance(data["is_primary"], bool):
            return None, Response(
                {"detail": "Primary contact must be true or false.",
                 "code": "invalid_is_primary"}, status=400)
        if (member is not None and member.is_primary
                and data["is_primary"] is False):
            return None, Response(
                {"detail": "Make another family member the "
                           "primary contact first, then this "
                           "member stops being primary.",
                 "code": "primary_required"}, status=400)
        cleaned["is_primary"] = data["is_primary"]
    return cleaned, None


class ProgramFamilyMembersView(APIView):
    """POST programs/{slug}/members/{family_id}/family-members/
    (supervisor): add a family member. No WhatsApp message is
    sent; an added adult verifies their number by signing in."""

    permission_classes = [IsAuthenticated]

    def post(self, request, slug, family_id):
        from django.db import transaction

        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        family = membership.family
        cleaned, error = _validate_organizer_member(
            family, dict(request.data))
        if error is not None:
            return error
        with transaction.atomic():
            if cleaned.get("is_primary"):
                family.members.filter(is_primary=True).update(
                    is_primary=False)
            member = FamilyMember.objects.create(
                family=family, phone_verified=False,
                profile_details_source="supervisor_create",
                **cleaned)
            if not family.members.filter(is_primary=True).exists():
                member.is_primary = True
                member.save(update_fields=["is_primary",
                                           "updated_at"])
        return Response(_organizer_member_payload(member, program),
                        status=201)


class ProgramFamilyMemberDetailView(APIView):
    """PATCH/DELETE programs/{slug}/members/{family_id}/
    family-members/{member_id}/ (supervisor)."""

    permission_classes = [IsAuthenticated]

    def _member(self, request, slug, family_id, member_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        member = get_object_or_404(
            FamilyMember, pk=member_id, family=membership.family)
        return program, membership.family, member

    def patch(self, request, slug, family_id, member_id):
        from django.db import transaction

        program, family, member = self._member(
            request, slug, family_id, member_id)
        cleaned, error = _validate_organizer_member(
            family, dict(request.data), member=member)
        if error is not None:
            return error
        with transaction.atomic():
            if cleaned.get("is_primary"):
                family.members.filter(is_primary=True).exclude(
                    pk=member.pk).update(is_primary=False)
            phone_changed = ("phone" in cleaned
                             and cleaned["phone"] != member.phone)
            for field, value in cleaned.items():
                setattr(member, field, value)
            if phone_changed:
                member.phone_verified = False
            member.profile_details_source = "supervisor_record"
            member.save()
        member.refresh_from_db()
        return Response(_organizer_member_payload(member, program))

    def delete(self, request, slug, family_id, member_id):
        _program, family, member = self._member(
            request, slug, family_id, member_id)
        if member.is_primary:
            return Response(
                {"detail": "The primary contact cannot be "
                           "removed. Make another family member "
                           "primary first.",
                 "code": "primary_required"}, status=400)
        if (member.phone and not family.members.exclude(
                pk=member.pk).exclude(phone="").exists()):
            return Response(
                {"detail": "A family must have at least one "
                           "number, so this member cannot be "
                           "removed until another member has a "
                           "number.",
                 "code": "family_needs_a_number"}, status=400)
        member.delete()
        return Response(status=204)


class ProgramFamilyMemberOrganizerView(APIView):
    """POST programs/{slug}/members/{family_id}/family-members/
    {member_id}/organizer/ {action: promote|demote} (organizer only).

    Only organizers see or use this: manage-scope resolution 404s
    for volunteers and coordinator-only users. Promote grants the
    member's number supervisor + coordinator (all shelters), so
    signing in from that number shows the organizer view. Demote
    deactivates those grants; the family stays volunteer. No
    WhatsApp message is sent either way. An organizer cannot demote
    themselves, and the last organizer cannot be demoted.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, slug, family_id, member_id):
        from django.contrib.auth import get_user_model
        from django.db import transaction

        from apps.shelters.models import CoordinatorAssignment

        from .models import ProgramSupervisor

        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        member = get_object_or_404(
            FamilyMember, pk=member_id, family=membership.family)
        action = str(request.data.get("action") or "").strip().lower()
        if action not in ("promote", "demote"):
            return Response(
                {"detail": "Send action promote or demote.",
                 "code": "action_required"}, status=400)
        phone = normalize_phone(member.phone)
        if member.is_minor or not phone:
            return Response(
                {"detail": "Only an adult family member with a "
                           "mobile number can be an organizer.",
                 "code": "number_required"}, status=400)
        User = get_user_model()
        user = member.user or User.objects.filter(phone=phone).first()
        if action == "demote":
            if user is None:
                return Response(_organizer_member_payload(member, program))
            if user.id == request.user.id:
                return Response(
                    {"detail": "You cannot demote yourself. Ask "
                               "another organizer.",
                     "code": "self_demote"}, status=400)
            active = ProgramSupervisor.objects.filter(
                program=program, is_active=True)
            if (active.filter(user=user).exists()
                    and active.values("user").distinct().count() <= 1):
                return Response(
                    {"detail": "This is the last organizer, so they "
                               "cannot be demoted.",
                     "code": "last_organizer"}, status=400)
            with transaction.atomic():
                active.filter(user=user).update(is_active=False)
                CoordinatorAssignment.objects.filter(
                    user=user, is_active=True,
                    shelter__program=program).update(is_active=False)
            return Response(_organizer_member_payload(member, program))
        with transaction.atomic():
            if user is None:
                user = User.objects.create(phone=phone, name=member.name)
            if member.user_id is None:
                member.user = user
                member.save(update_fields=["user", "updated_at"])
            ProgramSupervisor.objects.update_or_create(
                program=program, user=user,
                defaults={"is_active": True, "added_by": request.user})
            for shelter in Shelter.objects.filter(
                    program=program, is_active=True):
                CoordinatorAssignment.objects.update_or_create(
                    user=user, shelter=shelter,
                    defaults={"is_active": True})
        return Response(_organizer_member_payload(member, program))


class ProgramRosterView(APIView):
    """GET programs/{slug}/roster/?from=&to=&shelter=&status= (supervisor)."""

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        parsed = {}
        for param in ("from", "to"):
            value = request.query_params.get(param)
            if value:
                try:
                    parsed[param] = date_cls.fromisoformat(value)
                except ValueError:
                    return Response(
                        {"detail": f"'{param}' must be YYYY-MM-DD."}, status=400)
        return Response(services.program_roster(
            program, date_from=parsed.get("from"), date_to=parsed.get("to"),
            shelter_id=request.query_params.get("shelter"),
            status=request.query_params.get("status")))


class VolunteerHistoryView(APIView):
    """GET programs/{slug}/members/{family_id}/history/ (supervisor)."""

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug, family_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        return Response(services.volunteer_history(program, membership.family))


class ChannelTestView(APIView):
    """POST programs/{slug}/channel-config/test-{whatsapp,facebook,instagram}/

    Supervisor only, audit-logged. WhatsApp goes to the supervisor's
    own phone only (a different `phone` in the body is rejected).
    Live social tests require {confirm: true} — they publish publicly.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]
    channel = None

    def post(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        if self.channel == "whatsapp" and request.data.get("phone"):
            if normalize_phone(request.data["phone"]) != request.user.phone:
                return Response(
                    {"detail": "WhatsApp tests go to your own phone only."},
                    status=400)
        result = services.test_channel(
            program, self.channel, request.user,
            confirm=bool(request.data.get("confirm")))
        status_code = 409 if result["status"] == "requires_confirmation" else 200
        return Response(result, status=status_code)


class ClaimConflictsView(APIView):
    """GET programs/{slug}/claim-conflicts/?status=open (supervisor).

    OTP signups that could not safely claim a volunteer record in
    this program (already claimed by another login, ambiguous shared
    phone, or user already in another family). No silent merge ever
    happened; the supervisor resolves it with the families involved.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimConflictSerializer

        return ClaimConflictSerializer

    def get(self, request, slug):
        from apps.accounts.models import VolunteerClaimConflict
        from apps.accounts.serializers import ClaimConflictSerializer

        program = _program_or_404(request, slug, manage=True)
        qs = VolunteerClaimConflict.objects.filter(
            programs=program).select_related("user").prefetch_related(
            "programs", "members__family").distinct()
        status_filter = request.query_params.get("status", "open")
        if status_filter != "all":
            qs = qs.filter(status=status_filter)
        return Response(ClaimConflictSerializer(qs, many=True).data)


class ClaimConflictResolveView(APIView):
    """POST programs/{slug}/claim-conflicts/{id}/resolve/
    {status: resolved|dismissed, note?} (supervisor/admin).

    Marks the flag handled after manual resolution (e.g. correcting a
    phone on a record). It never links or merges anything itself.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimConflictSerializer

        return ClaimConflictSerializer

    def post(self, request, slug, conflict_id):
        from django.utils import timezone

        from apps.accounts.models import VolunteerClaimConflict
        from apps.accounts.serializers import ClaimConflictSerializer

        program = _program_or_404(request, slug, manage=True)
        conflict = get_object_or_404(
            VolunteerClaimConflict.objects.filter(programs=program).distinct(),
            pk=conflict_id)
        new_status = request.data.get("status", "resolved")
        if new_status not in (VolunteerClaimConflict.Status.RESOLVED,
                              VolunteerClaimConflict.Status.DISMISSED):
            return Response(
                {"detail": "status must be 'resolved' or 'dismissed'."},
                status=400)
        conflict.status = new_status
        conflict.resolution_note = str(request.data.get("note", ""))[:2000]
        conflict.resolved_by = request.user
        conflict.resolved_at = timezone.now()
        conflict.save(update_fields=["status", "resolution_note",
                                     "resolved_by", "resolved_at",
                                     "updated_at"])
        return Response(ClaimConflictSerializer(conflict).data)


class DuplicateReviewsView(APIView):
    """GET programs/{slug}/duplicate-reviews/?status=open (supervisor).

    Duplicate-phone uploads queued for merge review instead of being
    silently skipped, merged, or duplicated.
    """

    serializer_class = DuplicatePhoneReviewSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        qs = DuplicatePhoneReview.objects.filter(program=program) \
            .select_related("program", "existing_family",
                            "incoming_shelter", "uploaded_by",
                            "resolved_by")
        status_filter = request.query_params.get("status", "open")
        if status_filter != "all":
            qs = qs.filter(status=status_filter)
        return Response(DuplicatePhoneReviewSerializer(qs, many=True).data)


class DuplicateReviewResolveView(APIView):
    """POST programs/{slug}/duplicate-reviews/{id}/resolve/
    {action: merge_into_existing|create_separate|discard, note?}

    Merge preserves the existing family's memberships/history and
    deletes nothing. Supervisor only; resolution is audit-logged on
    the review row (who/when/action/note).
    """

    serializer_class = DuplicatePhoneReviewSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug, review_id):
        program = _program_or_404(request, slug, manage=True)
        review = get_object_or_404(
            DuplicatePhoneReview.objects.select_related("program"),
            pk=review_id, program=program)
        try:
            review = services.resolve_duplicate_review(
                review, str(request.data.get("action", "")),
                request.user, note=str(request.data.get("note", "")))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(DuplicatePhoneReviewSerializer(review).data)


def _set_main_shelter(program, family, shelter, actor):
    """Organizer-set main shelter for auto-scheduling, stored in the
    existing compatible fields: family.preferred_shelter plus the
    preferred (eligible, active) shelter mapping. Other preferred
    mappings in this program are demoted, never deleted."""
    from apps.shelters.models import ShelterVolunteer

    ShelterVolunteer.objects.filter(
        family=family, shelter__program=program, preferred=True,
    ).exclude(shelter=shelter).update(preferred=False)
    mapping, _ = ShelterVolunteer.objects.update_or_create(
        shelter=shelter, family=family,
        defaults={"is_active": True, "eligible": True,
                  "preferred": True,
                  "source": ShelterVolunteer.Source.SUPERVISOR,
                  "added_by": actor})
    if family.preferred_shelter_id != shelter.id:
        family.preferred_shelter = shelter
        family.save(update_fields=["preferred_shelter", "updated_at"])
    return mapping


class MemberWhatsAppOptInView(APIView):
    """POST programs/{slug}/members/{family_id}/whatsapp-opt-in/
    {status: attested|confirmed|opted_out|manual_only|auto, basis,
     main_shelter_id} (supervisor).

    Records an attestation or a volunteer-confirmed opt-in with a
    mandatory basis and audit event. manual_only/auto record the
    auto-scheduling level. Choosing auto requires main_shelter_id:
    it becomes the family's preferred/main shelter mapping, and the
    next open Sunday at that shelter (never before one week after
    the last successful cooking party, WhatsApp opt-in checked) is
    offered to the family; accepting it groups nearby unassigned
    shelters that Sunday through the existing accept path.
    main_shelter_id may also be sent with manual_only to update the
    main shelter without offering. A STOP opt-out can never be
    overridden here (409): only the volunteer re-opts-in (START
    reply, confirm link, or claim + explicit consent). A LEAVE
    program opt-out may be reversed by supervisor re-add with
    attestation, reactivating the membership.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug, family_id):
        from django.core.exceptions import ValidationError
        from django.db import transaction

        from apps.communications.optin import (
            OptInError,
            opt_in_payload,
            record_supervisor_opt_in,
        )
        from apps.shifts.services import (
            auto_scheduling_payload,
            offered_sunday_payload,
        )

        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership.objects.select_related("family"),
            program=program, family_id=family_id)
        family = membership.family
        status_value = str(request.data.get("status", ""))
        basis = str(request.data.get("basis", ""))
        main_shelter = None
        mapping = None
        offer_result = None
        try:
            if status_value == "config":
                # Family overrides of program auto-scheduling
                # defaults. Null clears back to the program default.
                from apps.communications.models import WhatsAppOptIn
                record, _ = WhatsAppOptIn.objects.get_or_create(
                    program=program, family=family)
                fields = {
                    "gap_days": "auto_gap_days",
                    "max_cooks_per_quarter":
                        "auto_max_cooks_per_quarter",
                    "confirmation_wait_days":
                        "auto_confirmation_wait_days",
                    "reminder_cadence_days":
                        "auto_reminder_cadence_days",
                }
                changed = []
                for key, field in fields.items():
                    if key not in request.data:
                        continue
                    value = request.data.get(key)
                    if value is not None:
                        try:
                            value = int(value)
                        except (TypeError, ValueError):
                            raise OptInError(
                                f"{key} must be a whole number or null.",
                                code="invalid_config") from None
                        if value < 0 or value > 365:
                            raise OptInError(
                                f"{key} must be between 0 and 365.",
                                code="invalid_config")
                    setattr(record, field, value)
                    changed.append(field)
                if changed:
                    record.save(update_fields=changed + ["updated_at"])
            elif status_value in ("manual_only", "auto"):
                if not basis.strip():
                    raise OptInError("A basis is required.",
                                     code="basis_required")
                main_shelter_id = (
                    request.data.get("main_shelter_id")
                    or request.data.get("preferred_shelter_id")
                    or request.data.get("shelter_id"))
                if status_value == "auto" and not main_shelter_id:
                    raise OptInError(
                        "Choose the main shelter for auto-scheduling.",
                        code="main_shelter_required")
                if main_shelter_id:
                    try:
                        main_shelter = Shelter.objects.filter(
                            pk=main_shelter_id, program=program,
                            is_active=True).first()
                    except (ValidationError, ValueError, TypeError):
                        main_shelter = None
                    if main_shelter is None:
                        raise OptInError(
                            "main_shelter_id must be an active shelter "
                            "in this program.",
                            code="invalid_main_shelter")
                from apps.communications.optin import (
                    set_auto_scheduling_opt_out,
                )

                with transaction.atomic():
                    set_auto_scheduling_opt_out(
                        program, family,
                        status_value == "manual_only",
                        "supervisor_record", recorded_by=request.user,
                        basis=basis.strip())
                    if main_shelter is not None:
                        mapping = _set_main_shelter(
                            program, family, main_shelter, request.user)
                    if status_value == "auto":
                        from apps.shifts.services import (
                            offer_next_open_sunday_to_family,
                        )

                        offer_result = offer_next_open_sunday_to_family(
                            program, family, main_shelter,
                            actor=request.user)
            else:
                record_supervisor_opt_in(
                    program, family, status_value, basis, request.user)
        except OptInError as exc:
            data = {"detail": exc.message}
            if exc.code:
                data["code"] = exc.code
            return Response(data, status=exc.status)

        family.refresh_from_db()
        auto = auto_scheduling_payload(program, family)
        offer = offer_result["offer"] if offer_result else None
        if status_value == "auto":
            # The Sunday this action offered (or already had live at
            # the main shelter); null when none could be offered.
            offered = offered_sunday_payload(offer)
            auto["offered_sunday"] = offered
            auto["next_offered_sunday"] = offered
        else:
            offered = auto["offered_sunday"]
        from apps.shifts.serializers import ShiftOfferSerializer

        return Response({
            "family_id": str(membership.family_id),
            "whatsapp_opt_in": opt_in_payload(program, family),
            "auto_scheduling": auto,
            "main_shelter_id": auto["main_shelter_id"],
            "main_shelter_name": auto["main_shelter_name"],
            "main_shelter": auto["main_shelter"],
            "preferred_shelter_id": auto["main_shelter_id"],
            "shelter_mapping": ({
                "id": str(mapping.id),
                "shelter_id": str(mapping.shelter_id),
                "shelter_name": main_shelter.name,
                "eligible": mapping.eligible,
                "preferred": mapping.preferred,
                "is_main_shelter": True,
                "is_main": True,
                "is_active": mapping.is_active,
                "source": mapping.source,
            } if mapping is not None else None),
            "offered_sunday": offered,
            "next_offered_sunday": offered,
            "offer": (ShiftOfferSerializer(offer).data
                      if offer is not None else None),
            "offer_created": bool(offer_result and offer_result["created"]),
            "offer_reason": (offer_result["reason"]
                             if offer_result else None),
            "last_successful_cooking_party_date":
                auto["last_successful_cooking_party_date"],
            "auto_scheduling_eligible_from":
                auto["auto_scheduling_eligible_from"],
            "eligible_from": auto["eligible_from"],
        })


class MyAutoSchedulingView(APIView):
    """POST programs/{slug}/me/auto-scheduling/ {enabled: bool}

    The family turns its own auto-scheduling on or off. Turning
    off always works. Turning on requires an organizer-set main
    shelter (preferred, eligible, active mapping the family did
    not create by self-joining); without one, the request is
    recorded for organizers and auto-scheduling stays off.
    Turning on offers the next open Sunday at the main shelter,
    subject to the one-week eligibility and WhatsApp opt-in
    rules. A WhatsApp program opt-out cannot be overridden here.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        from django.db import transaction

        from apps.communications.models import WhatsAppOptIn
        from apps.communications.optin import (
            get_opt_in,
            request_auto_scheduling,
            set_auto_scheduling_opt_out,
        )
        from apps.shelters.models import ShelterVolunteer
        from apps.shifts.services import (
            auto_scheduling_payload,
            offered_sunday_payload,
        )

        program = _program_or_404(request, slug)
        family = get_user_family(request.user)
        if family is None or not ProgramMembership.objects.filter(
                program=program, family=family,
                status=ProgramMembership.Status.ACTIVE).exists():
            from django.http import Http404

            raise Http404("Program not found.")
        enabled = request.data.get("enabled")
        if enabled is None and request.data.get("status") in (
                "auto", "manual_only"):
            enabled = request.data["status"] == "auto"
        if not isinstance(enabled, bool):
            return Response(
                {"detail": "Send enabled as true or false.",
                 "code": "enabled_required"}, status=400)

        record = get_opt_in(program, family)
        if enabled and record is not None and (
                record.status == WhatsAppOptIn.Status.OPTED_OUT):
            return Response(
                {"detail": "WhatsApp messages are opted out, so "
                           "auto-scheduling cannot be turned on. "
                           "Reply START on WhatsApp first.",
                 "code": "whatsapp_opted_out"}, status=409)

        mapping = (ShelterVolunteer.objects.filter(
            family=family, shelter__program=program,
            shelter__is_active=True, is_active=True, eligible=True,
            preferred=True).exclude(
                source=ShelterVolunteer.Source.SELF)
            .select_related("shelter")
            .order_by("-updated_at").first())
        main_shelter = mapping.shelter if mapping else None
        offer_result = None
        request_pending = False
        with transaction.atomic():
            if not enabled:
                set_auto_scheduling_opt_out(
                    program, family, True, "family_self",
                    recorded_by=request.user,
                    basis="Family turned off auto-scheduling "
                          "in the app")
            elif main_shelter is None:
                request_auto_scheduling(
                    program, family, recorded_by=request.user)
                request_pending = True
            else:
                set_auto_scheduling_opt_out(
                    program, family, False, "family_self",
                    recorded_by=request.user,
                    basis="Family turned on auto-scheduling "
                          f"in the app (main shelter: "
                          f"{main_shelter.name})")
                from apps.shifts.services import (
                    offer_next_open_sunday_to_family,
                )

                offer_result = offer_next_open_sunday_to_family(
                    program, family, main_shelter,
                    actor=request.user)

        family.refresh_from_db()
        auto = auto_scheduling_payload(program, family)
        offer = offer_result["offer"] if offer_result else None
        offered = (offered_sunday_payload(offer) if offer_result
                   else auto["offered_sunday"])
        if offer_result:
            auto["offered_sunday"] = offered
            auto["next_offered_sunday"] = offered
        detail = (
            "Auto-scheduling is off. Your family can still pick "
            "Sundays itself." if not enabled else
            "Request sent to an organizer to set your main "
            "shelter. Auto-scheduling stays off until then."
            if request_pending else
            f"Auto-scheduling is on for {main_shelter.name}.")
        return Response({
            "detail": detail,
            "family_id": str(family.id),
            "auto_scheduling": auto,
            "main_shelter_id": auto["main_shelter_id"],
            "main_shelter_name": auto["main_shelter_name"],
            "main_shelter": auto["main_shelter"],
            "offered_sunday": offered,
            "next_offered_sunday": offered,
            "offer_created": bool(
                offer_result and offer_result["created"]),
            "offer_reason": (
                "main_shelter_required" if request_pending else
                offer_result["reason"] if offer_result else None),
            "request_pending": request_pending,
            "last_successful_cooking_party_date":
                auto["last_successful_cooking_party_date"],
            "auto_scheduling_eligible_from":
                auto["auto_scheduling_eligible_from"],
            "eligible_from": auto["eligible_from"],
        })


class MyWhatsAppMessagesView(APIView):
    """GET/POST programs/{slug}/me/whatsapp-messages/ {enabled: bool}

    The family profile toggle. On by default (sign-in and
    welcome-no-opt-out both mean opted in). Turning off stops all
    program WhatsApp messages (membership and manual Sunday
    picking stay; auto-scheduling turns off). Turning on is the
    family's own re-opt-in and clears even a STOP suppression.
    Organizers have no consent controls.
    """

    permission_classes = [IsAuthenticated]

    def _family_program(self, request, slug):
        program = _program_or_404(request, slug)
        family = get_user_family(request.user)
        if family is None or not ProgramMembership.objects.filter(
                program=program, family=family).exists():
            from django.http import Http404

            raise Http404("Program not found.")
        return program, family

    def get(self, request, slug):
        from apps.communications.optin import whatsapp_messages_enabled

        program, family = self._family_program(request, slug)
        return Response({
            "enabled": whatsapp_messages_enabled(program, family)})

    def post(self, request, slug):
        from apps.communications.optin import (
            set_family_whatsapp_messages,
            whatsapp_messages_enabled,
        )

        program, family = self._family_program(request, slug)
        enabled = request.data.get("enabled")
        if not isinstance(enabled, bool):
            return Response(
                {"detail": "Send enabled as true or false.",
                 "code": "enabled_required"}, status=400)
        set_family_whatsapp_messages(program, family, enabled,
                                     request.user)
        return Response({
            "enabled": whatsapp_messages_enabled(program, family),
            "detail": ("WhatsApp messages are on." if enabled else
                       "WhatsApp messages are off. You can still "
                       "pick Sundays in the app and turn messages "
                       "back on any time.")})


class ClaimEventsView(APIView):
    """GET programs/{slug}/claim-events/?status= (supervisor).

    Phone-only records claimed via OTP in this program, with
    name-mismatch / sensitive-history flags for review.
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimEventSerializer

        return ClaimEventSerializer

    def get(self, request, slug):
        from apps.accounts.models import VolunteerClaimEvent
        from apps.accounts.serializers import ClaimEventSerializer

        program = _program_or_404(request, slug, manage=True)
        qs = VolunteerClaimEvent.objects.filter(programs=program) \
            .select_related("family", "member", "user") \
            .prefetch_related("programs").distinct()
        status_filter = request.query_params.get("status")
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)
        return Response(ClaimEventSerializer(qs, many=True).data)


class ClaimEventActionView(APIView):
    """POST programs/{slug}/claim-events/{id}/action/
    {action: flag|revoke_link|clear, note?} (supervisor).

    OTP is the primary proof of phone ownership, so claims proceed;
    a supervisor who spots a problem can flag the claim, or revoke
    the claim link pending review (the login is unlinked from the
    volunteer record; history stays with the family, nothing is
    deleted, and the volunteer can re-claim once resolved).
    """

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        from apps.accounts.serializers import ClaimEventSerializer

        return ClaimEventSerializer

    def post(self, request, slug, event_id):
        from django.utils import timezone

        from apps.accounts.models import VolunteerClaimEvent
        from apps.accounts.serializers import ClaimEventSerializer

        program = _program_or_404(request, slug, manage=True)
        event = get_object_or_404(
            VolunteerClaimEvent.objects.filter(programs=program)
            .select_related("member", "family", "user").distinct(),
            pk=event_id)
        action = str(request.data.get("action", ""))
        if action == "flag":
            event.status = VolunteerClaimEvent.Status.FLAGGED
        elif action == "clear":
            event.status = VolunteerClaimEvent.Status.CLEARED
        elif action == "revoke_link":
            member = event.member
            if member is not None and event.user_id is not None and \
                    member.user_id == event.user_id:
                member.user = None
                member.phone_verified = False
                member.save(update_fields=["user", "phone_verified",
                                           "updated_at"])
            event.status = VolunteerClaimEvent.Status.LINK_REVOKED
        else:
            return Response(
                {"detail": "action must be 'flag', 'revoke_link', or "
                           "'clear'."}, status=400)
        event.reviewed_by = request.user
        event.reviewed_at = timezone.now()
        event.review_note = str(request.data.get("note", ""))[:2000]
        event.save(update_fields=["status", "reviewed_by", "reviewed_at",
                                  "review_note", "updated_at"])
        return Response(ClaimEventSerializer(event).data)


class WhatsAppSendBatchesView(APIView):
    """GET programs/{slug}/whatsapp-send-batches/ (supervisor).

    Staged welcome trial batches with cumulative + per-chunk metrics
    (sent/delivered/read/replies/stay/manual-only/program
    opt-outs/STOPs/blocks/invalid), per-chunk warning reasons, and
    the observation window (unlock time + locked state).
    """

    serializer_class = WhatsAppSendBatchSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        from apps.communications.batches import batch_payload, recompute_metrics
        from apps.communications.models import WhatsAppSendBatch

        program = _program_or_404(request, slug, manage=True)
        batches = WhatsAppSendBatch.objects.filter(program=program) \
            .select_related("program", "last_continued_by",
                            "warning_acknowledged_by")
        return Response([batch_payload(recompute_metrics(b))
                         for b in batches])


class WhatsAppSendBatchActionView(APIView):
    """POST programs/{slug}/whatsapp-send-batches/{id}/{action}/
    action: continue {confirm?, override_observation_window?,
    override_reason?} | pause | cleanup
    {family_ids, action: remove|mark, note?} (supervisor).

    The next chunk never auto-sends. Continuing past an active
    per-chunk warning requires confirm=true; continuing inside the
    observation window (default 24h after the last chunk) requires
    override_observation_window=true plus a non-empty
    override_reason. Both are audit-logged with who acted.
    """

    serializer_class = WhatsAppSendBatchSerializer
    permission_classes = [IsAuthenticated]
    action = None

    def post(self, request, slug, batch_id):
        from apps.communications.batches import (
            BatchError,
            batch_payload,
            cleanup_batch,
            continue_batch,
            pause_batch,
        )
        from apps.communications.models import WhatsAppSendBatch

        program = _program_or_404(request, slug, manage=True)
        batch = get_object_or_404(
            WhatsAppSendBatch.objects.select_related("program"),
            pk=batch_id, program=program)
        try:
            if self.action == "continue":
                batch = continue_batch(
                    batch, request.user,
                    confirm=bool(request.data.get("confirm")),
                    override_acknowledged=bool(
                        request.data.get("override_observation_window")
                        or request.data.get(
                            "observation_override_acknowledged")),
                    override_reason=str(
                        request.data.get("override_reason", "") or ""))
            elif self.action == "pause":
                batch = pause_batch(batch, request.user)
            elif self.action == "cleanup":
                family_ids = request.data.get("family_ids") or []
                affected = cleanup_batch(
                    batch, family_ids,
                    str(request.data.get("action", "")), request.user,
                    note=str(request.data.get("note", "")))
                data = batch_payload(batch)
                data["cleanup_affected_family_ids"] = affected
                return Response(data)
            else:  # pragma: no cover - URL-constrained
                return Response({"detail": "Unknown action."}, status=400)
        except BatchError as exc:
            batch.refresh_from_db()
            data = {"detail": exc.message,
                    "batch": batch_payload(batch)}
            if exc.code:
                data["code"] = exc.code
            return Response(data, status=exc.status)
        return Response(batch_payload(batch))
