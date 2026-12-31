"""Program API.

- GET  programs/                     programs the caller belongs to
                                     (admin: all; anonymous: default only)
- POST programs/                     global admin creates a program
- GET  programs/mine/                my programs + my role in each
- GET  programs/{slug}/              detail (member/supervisor/admin)
- PATCH programs/{slug}/             supervisor of it / admin edits
- GET  programs/{slug}/signup/       public signup info (branding+shelters)
- GET  programs/{slug}/members/      supervisor/admin/coordinator of
                                     the program lists families
                                     (read-only, privacy-safe)
- POST programs/{slug}/members/      supervisor adds family by phone
- DELETE programs/{slug}/members/{family_id}/  supervisor removes
- POST programs/{slug}/join/         join with my family (signup flow)
- GET/POST programs/{slug}/supervisors/  admin manages supervisors
- GET/PATCH programs/{slug}/channel-config/  supervisor channel settings
                                     (secrets write-only, masked reads)
Cross-program access returns 404 so other programs stay invisible.
"""
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import get_user_family
from apps.core.utils import normalize_phone
from apps.families.models import Family, FamilyMember

from .models import (
    SECRET_FIELDS,
    ChannelConfigAuditLog,
    Program,
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from .permissions import (
    can_access_program,
    can_coordinate_program,
    can_manage_program,
    is_global_admin,
    user_program_ids,
)
from .serializers import (
    ChannelConfigSerializer,
    ProgramMembershipSerializer,
    ProgramSerializer,
    ProgramSupervisorSerializer,
    PublicProgramSerializer,
)


def _program_or_404(request, slug, manage=False):
    program = get_object_or_404(Program, slug=slug)
    allowed = can_manage_program(request.user, program) if manage \
        else can_access_program(request.user, program)
    if not allowed:
        # 404, not 403: other programs are invisible, not just locked.
        from django.http import Http404

        raise Http404("Program not found.")
    return program


class ProgramListCreateView(APIView):
    serializer_class = ProgramSerializer

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [IsAuthenticated()]

    @extend_schema(operation_id="programs_list")
    def get(self, request):
        ids = user_program_ids(request.user)
        qs = Program.objects.filter(is_active=True)
        if ids is not None:
            qs = qs.filter(pk__in=ids)
        return Response(ProgramSerializer(
            qs, many=True, context={"request": request}).data)

    @extend_schema(operation_id="programs_create")
    def post(self, request):
        if not is_global_admin(request.user):
            return Response(
                {"detail": "Only a global admin can create a program. "
                           "Organizers with setup access manage their own program."},
                status=403)
        serializer = ProgramSerializer(data=request.data,
                                       context={"request": request})
        serializer.is_valid(raise_exception=True)
        program = serializer.save()
        ProgramChannelConfig.objects.get_or_create(program=program)
        return Response(ProgramSerializer(
            program, context={"request": request}).data, status=201)


class MyProgramsView(APIView):
    serializer_class = ProgramSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ids = user_program_ids(request.user)
        qs = Program.objects.filter(is_active=True)
        if ids is not None:
            qs = qs.filter(pk__in=ids)
        return Response(ProgramSerializer(
            qs, many=True, context={"request": request}).data)


class ProgramDetailView(APIView):
    serializer_class = ProgramSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = _program_or_404(request, slug)
        return Response(ProgramSerializer(
            program, context={"request": request}).data)

    def patch(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        data = {k: v for k, v in request.data.items()
                if k not in ("slug", "is_default")}
        serializer = ProgramSerializer(program, data=data, partial=True,
                                       context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PublicProgramSignupView(APIView):
    """GET programs/{slug}/signup/ — what a signup link shows.

    Legacy shelter-only links resolve through
    GET programs/signup-by-shelter/{shelter_slug}/ to the default
    program, so old Facebook/WhatsApp posts keep working.
    """

    serializer_class = PublicProgramSerializer
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, slug=None, shelter_slug=None):
        if shelter_slug:
            from apps.shelters.models import Shelter

            program = get_default_program()
            shelter = get_object_or_404(
                Shelter, program=program, slug=shelter_slug, is_active=True)
            data = PublicProgramSerializer(program).data
            data["selected_shelter_slug"] = shelter.slug
            return Response(data)
        program = get_object_or_404(Program, slug=slug, is_active=True)
        return Response(PublicProgramSerializer(program).data)


ACCESS_SETTINGS_ONLY = {
    "detail": "Organizer access changes only in Profile > "
              "Program settings.",
    "code": "access_settings_only"}


class ProgramAccessSettingsView(APIView):
    """GET/POST programs/{slug}/access-settings/ (organizer only).

    The ONLY in-app place organizer access or blocked numbers
    change. POST {action, phone, name?} with action in
    add_organizer | remove_organizer | block | unblock |
    beta_add | beta_remove.
    """

    serializer_class = ProgramSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        from .access import access_settings_payload

        program = _program_or_404(request, slug, manage=True)
        return Response(access_settings_payload(program, request.user))

    def post(self, request, slug):
        from .access import (
            access_settings_payload,
            add_organizer,
            beta_add,
            beta_remove,
            block_number,
            remove_organizer,
            unblock_number,
        )

        program = _program_or_404(request, slug, manage=True)
        action = str(request.data.get("action") or "").strip()
        phone = request.data.get("phone", "")
        try:
            if action == "add_organizer":
                add_organizer(program, request.user, phone,
                              name=str(request.data.get("name") or ""))
            elif action == "remove_organizer":
                remove_organizer(program, request.user, phone)
            elif action == "block":
                block_number(program, request.user, phone)
            elif action == "unblock":
                unblock_number(program, request.user, phone)
            elif action == "beta_add":
                beta_add(program, request.user, phone)
            elif action == "beta_remove":
                beta_remove(program, request.user, phone)
            elif action in ("require_invite_on", "require_invite_off"):
                program.requires_organizer_invite = (
                    action == "require_invite_on")
                program.save(update_fields=[
                    "requires_organizer_invite", "updated_at"])
            else:
                return Response(
                    {"detail": "Choose add_organizer, remove_organizer, "
                               "block, unblock, beta_add, beta_remove, "
                               "require_invite_on, or require_invite_off.",
                     "code": "action_required"}, status=400)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        program.refresh_from_db()
        return Response(access_settings_payload(program, request.user))


class ProgramJoinView(APIView):
    """POST programs/{slug}/join/

    Joining via a signup link: my family becomes a member of this
    program only. Signup never maps the family to a shelter: a
    legacy shelter_id/shelter_slug in the body is accepted for
    compatibility and ignored (no shelter mapping). The family
    picks a nearby shelter later (shelters/{id}/join/ or the
    auto-scheduling turn-on), which maps its 10-mile neighbors
    too.
    """

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        program = get_object_or_404(Program, slug=slug, is_active=True)
        family = get_user_family(request.user)
        if family is None:
            return Response(
                {"detail": "Register your family first, then join Annalakshmi."},
                status=400)
        from .access import BLOCKED_CODE, BLOCKED_DETAIL, user_blocked

        if user_blocked(program, request.user, family):
            return Response({"detail": BLOCKED_DETAIL,
                             "code": BLOCKED_CODE}, status=403)
        if program.requires_organizer_invite and not (
                ProgramMembership.objects.filter(
                    program=program, family=family,
                    status=ProgramMembership.Status.ACTIVE).exists()):
            return Response(
                {"detail": "This program is invite-only. Ask an "
                           "organizer to invite your number, then "
                           "open that invite link.",
                 "code": "organizer_invite_required"}, status=403)
        membership, created = ProgramMembership.objects.update_or_create(
            program=program, family=family,
            defaults={"status": ProgramMembership.Status.ACTIVE,
                      "joined_via": request.data.get("joined_via", "signup_link"),
                      "added_by": request.user})
        # Joining yourself through a signup link after WhatsApp OTP
        # verification is a confirmed opt-in (never overrides an
        # earlier opt-out without explicit consent).
        from apps.communications.models import WhatsAppOptIn
        from apps.communications.optin import ensure_opt_in

        ensure_opt_in(
            program, family, status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Joined the program via signup link after WhatsApp "
                  "OTP verification",
            source="signup", recorded_by=request.user,
            volunteer_action=bool(
                request.data.get("whatsapp_opt_in_consent")))
        data = ProgramMembershipSerializer(membership).data
        data["program"] = ProgramSerializer(
            program, context={"request": request}).data
        return Response(data, status=201 if created else 200)


class ProgramMembersView(APIView):
    """GET: supervisor/admin, or a coordinator of any shelter in this
    program (read-only, privacy-safe rows — see serializer; a plain
    volunteer of the program gets 403, a coordinator/volunteer of
    another program gets 404). POST stays supervisor/admin only."""

    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = get_object_or_404(Program, slug=slug)
        if not can_coordinate_program(request.user, program):
            if can_access_program(request.user, program):
                return Response(
                    {"detail": "Only an organizer of this program can list its "
                               "volunteers."}, status=403)
            from django.http import Http404

            raise Http404("Program not found.")
        qs = program.memberships.filter(
            status=ProgramMembership.Status.ACTIVE)
        q = (request.query_params.get("q") or "").strip()
        if q:
            # Volunteer search: family name, member name, or a
            # shelter the family is actively mapped to (there is
            # no main shelter to search by).
            from django.db.models import Q

            qs = qs.filter(
                Q(family__name__icontains=q)
                | Q(family__members__name__icontains=q)
                | Q(family__shelter_mappings__shelter__name__icontains=q,
                    family__shelter_mappings__is_active=True,
                    family__shelter_mappings__eligible=True,
                    family__shelter_mappings__shelter__program=program)
            ).distinct()
        qs = qs.select_related("family", "program").prefetch_related(
            "family__members", "family__shelter_mappings__shelter",
            "family__whatsapp_opt_ins")
        rows = list(qs)
        # Assign pool fairness (bulk). ?shelter=<id> (a shelter in
        # this program) sets mapped_here vs that shelter; without
        # it that flag is false.
        shelter = None
        shelter_id = request.query_params.get("shelter")
        if shelter_id:
            from django.core.exceptions import ValidationError

            from apps.shelters.models import Shelter

            try:
                shelter = Shelter.objects.filter(
                    pk=shelter_id, program=program).first()
            except ValidationError:
                shelter = None
            if shelter is None:
                return Response(
                    {"detail": "shelter must be a shelter in this program."},
                    status=400)
        from apps.shifts.fairness import fairness_for_families
        from apps.shifts.models import ShiftOffer
        from apps.shifts.services import (
            last_successful_cooking_party_dates,
        )

        family_ids = [r.family_id for r in rows]
        # Bulk auto-scheduling eligibility + live offered Signup.
        offered_by_family = {}
        for offer in ShiftOffer.objects.filter(
                family_id__in=family_ids,
                status=ShiftOffer.Status.OFFERED,
                shift__shelter__program=program,
                shift__date__gte=timezone.localdate(),
        ).select_related("shift", "shift__shelter").order_by(
                "shift__date", "offered_at"):
            offered_by_family.setdefault(offer.family_id, offer)
        context = {
            "request": request,
            "fairness_shelter": shelter,
            "fairness_by_family": fairness_for_families(
                [r.family for r in rows], shelter=shelter),
            "auto_eligibility_by_family":
                last_successful_cooking_party_dates(program, family_ids),
            "auto_offered_by_family": offered_by_family,
        }
        from .services import past_cook_photos_by_family

        context["past_cook_photos_by_family"] = \
            past_cook_photos_by_family(program, family_ids)
        # Which listed families hold organizer access (bulk).
        from apps.families.models import FamilyMember as _FM
        from apps.shelters.models import CoordinatorAssignment as _CA
        _org_user_ids = set(ProgramSupervisor.objects.filter(
            program=program, is_active=True).values_list(
                "user_id", flat=True))
        _org_user_ids |= set(_CA.objects.filter(
            shelter__program=program, is_active=True).values_list(
                "user_id", flat=True))
        context["include_member_phones"] = bool(
            request.user.is_staff or request.user.is_superuser
            or ProgramSupervisor.objects.filter(
                program=program, user=request.user,
                is_active=True).exists())
        # Pending invites (any source) + blocked, bulk, for the
        # "No Signup or invite yet" / invitations-off filters.
        from django.db.models import Count as _Count

        context["pending_invite_count_by_family"] = {
            row["family_id"]: row["n"]
            for row in ShiftOffer.objects.filter(
                family_id__in=family_ids,
                status=ShiftOffer.Status.OFFERED,
                shift__shelter__program=program,
                shift__date__gte=timezone.localdate(),
            ).values("family_id").annotate(n=_Count("id"))}
        from apps.core.utils import normalize_phone as _norm

        from .access import blocked_numbers as _blocked_numbers

        _blocked = set(_blocked_numbers(program))
        context["blocked_family_ids"] = {
            r.family_id for r in rows if _blocked and any(
                _norm(m.phone) in _blocked
                for m in r.family.members.all() if m.phone)}
        context["organizer_family_ids"] = set(_FM.objects.filter(
            user_id__in=_org_user_ids, family_id__in=family_ids
        ).values_list("family_id", flat=True))
        return Response(ProgramMembershipSerializer(
            rows, many=True, context=context).data)

    def post(self, request, slug):
        """Add an existing family by primary phone (or family_id), or
        create a phone-only volunteer with name + phone.

        WhatsApp opt-in: `whatsapp_opt_in_basis` (or
        `attest_whatsapp_opt_in: true` for the standard basis) records
        the supervisor's attestation that this existing volunteer
        agreed to WhatsApp coordination; without a basis the opt-in
        stays unknown and no shift messages are sent.
        """
        program = _program_or_404(request, slug, manage=True)
        family = None
        if request.data.get("family_id"):
            family = get_object_or_404(Family, pk=request.data["family_id"])
        elif request.data.get("phone"):
            phone = normalize_phone(request.data["phone"])
            member = FamilyMember.objects.filter(phone=phone) \
                .select_related("family").first()
            if member is None:
                name = (request.data.get("name") or "").strip()
                if not name:
                    return Response(
                        {"detail": "No family found for that phone. Provide "
                                   "name to create a phone-only volunteer "
                                   "(no account needed), or ask them to sign "
                                   "up: " f"{program.signup_url()}"},
                        status=404)
                # Legacy email/city/area params are ignored:
                # families carry no contact email or location.
                family = Family.objects.create(
                    name=request.data.get("family_name") or name)
                FamilyMember.objects.create(
                    family=family, user=None, name=name,
                    relationship=FamilyMember.Relationship.SELF,
                    phone=phone, is_primary=True,
                    profile_details_source="supervisor_create")
            else:
                family = member.family
        else:
            return Response({"detail": "phone or family_id is required."},
                            status=400)
        from .access import BLOCKED_CODE, BLOCKED_DETAIL, user_blocked

        if user_blocked(program, request.user, family):
            return Response({"detail": BLOCKED_DETAIL,
                             "code": BLOCKED_CODE}, status=403)
        if program.requires_organizer_invite and not (
                ProgramMembership.objects.filter(
                    program=program, family=family,
                    status=ProgramMembership.Status.ACTIVE).exists()):
            return Response(
                {"detail": "This program is invite-only. Ask an "
                           "organizer to invite your number, then "
                           "open that invite link.",
                 "code": "organizer_invite_required"}, status=403)
        membership, created = ProgramMembership.objects.update_or_create(
            program=program, family=family,
            defaults={"status": ProgramMembership.Status.ACTIVE,
                      "joined_via": "supervisor", "added_by": request.user})
        from apps.communications.optin import (
            DEFAULT_ATTESTATION_BASIS,
            opt_in_payload,
        )
        from apps.programs.services import _record_upload_opt_in

        basis = str(request.data.get("whatsapp_opt_in_basis")
                    or request.data.get("opt_in_basis") or "").strip()
        if not basis and request.data.get("attest_whatsapp_opt_in"):
            basis = DEFAULT_ATTESTATION_BASIS
        _record_upload_opt_in(program, family, basis, request.user,
                              source="supervisor_create")
        data = ProgramMembershipSerializer(membership).data
        data["whatsapp_opt_in"] = opt_in_payload(program, family)
        return Response(data, status=201 if created else 200)


class ProgramMemberRemoveView(APIView):
    serializer_class = ProgramMembershipSerializer
    permission_classes = [IsAuthenticated]

    def delete(self, request, slug, family_id):
        program = _program_or_404(request, slug, manage=True)
        membership = get_object_or_404(
            ProgramMembership, program=program, family_id=family_id)
        from .services import soft_remove_member

        soft_remove_member(program, membership)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProgramSupervisorsView(APIView):
    serializer_class = ProgramSupervisorSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        return Response(ProgramSupervisorSerializer(
            program.supervisors.select_related("user"), many=True).data)

    def post(self, request, slug):
        return Response(ACCESS_SETTINGS_ONLY, status=410)


class ProgramChannelConfigView(APIView):
    """Supervisor-editable WhatsApp/FB/IG settings for one program.

    Secrets are write-only: PATCH accepts them, GET returns only
    configured + masked last-4. Sending an empty string clears a
    secret; omitting a field leaves it unchanged.
    """

    serializer_class = ChannelConfigSerializer
    permission_classes = [IsAuthenticated]

    def _config(self, request, slug):
        program = _program_or_404(request, slug, manage=True)
        config, _ = ProgramChannelConfig.objects.get_or_create(program=program)
        return program, config

    def get(self, request, slug):
        _, config = self._config(request, slug)
        return Response(ChannelConfigSerializer(config).data)

    def patch(self, request, slug):
        program, config = self._config(request, slug)
        data = dict(request.data)
        secret_updates = {}
        for field in SECRET_FIELDS:
            if field in data:
                secret_updates[field] = data.pop(field)
        serializer = ChannelConfigSerializer(config, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        changed = sorted(serializer.validated_data.keys())
        serializer.save(last_updated_by=request.user)
        for field, value in secret_updates.items():
            config.set_secret(field, value or "")
            changed.append(field)
        if secret_updates:
            config.save(update_fields=[
                *[f"{f}_enc" for f in secret_updates], "updated_at"])
        if changed:
            ChannelConfigAuditLog.objects.create(
                program=program, changed_by=request.user,
                changed_fields=sorted(set(changed)))
        config.refresh_from_db()
        return Response(ChannelConfigSerializer(config).data)


class ProgramSupervisorDetailView(APIView):
    """DELETE programs/{slug}/supervisors/{user_id}/ — global admin only
    (appointing/removing supervisors stays admin-only; a supervisor
    cannot mint or remove peers). Multiple supervisors per program:
    removing one leaves the others fully functional. The last active
    supervisor cannot be removed (appoint a successor first)."""

    serializer_class = ProgramSupervisorSerializer
    permission_classes = [IsAuthenticated]

    def delete(self, request, slug, user_id):
        return Response(ACCESS_SETTINGS_ONLY, status=410)
