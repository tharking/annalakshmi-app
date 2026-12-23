from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.communications.providers import (
    button_payload,
    first_name,
    send_whatsapp,
)
from apps.core.permissions import get_user_family
from apps.core.utils import (
    is_placeholder_family_name,
    is_placeholder_person_name,
    normalize_phone,
)

from .models import Consent, FamilyMember
from .serializers import ConsentSerializer, FamilyMemberSerializer, FamilySerializer


def _phone_clash_response(phone, family, exclude_member=None):
    """409 if a member phone would collide with another identity.

    A phone is a login/claim key: letting a family record take a
    number that belongs to another login or another family's
    volunteer record creates claim conflicts later. Changing your
    OWN login number goes through the verified phone-change flow
    (POST me/phone-change/request/), never a direct member edit.
    """
    from apps.accounts.models import User

    if not phone:
        return None
    if User.objects.filter(phone=phone).exists():
        return Response(
            {"detail": "That number is already used by someone who signs in with it. "
             "Leave it blank, or use their own number.",
             "code": "phone_taken_by_user"}, status=409)
    clash = FamilyMember.objects.filter(phone=phone).exclude(
        family=family)
    if exclude_member is not None:
        clash = clash.exclude(pk=exclude_member.pk)
    if clash.exists():
        return Response(
            {"detail": "That number is already on another volunteer family's record. "
             "Leave it blank, or check the number.",
             "code": "phone_taken_by_volunteer"}, status=409)
    return None


_DETAIL_FIELDS = {"date_of_birth": "date_of_birth_verified"}


def _join_shelter_from_signup(request, family, program):
    """shelter_slug/shelter_id on family registration joins that
    shelter (mapping + preferred). Returns an error Response for an
    unknown shelter, else None. No shelter given = no-op."""
    shelter_slug = request.data.get("shelter_slug")
    shelter_id = request.data.get("shelter_id")
    if not shelter_slug and not shelter_id:
        return None
    from apps.shelters.models import Shelter, ShelterVolunteer

    qs = Shelter.objects.filter(program=program, is_active=True)
    shelter = (qs.filter(pk=shelter_id).first() if shelter_id
               else qs.filter(slug=shelter_slug).first())
    if shelter is None:
        return Response(
            {"detail": "We could not find that shelter. Check the "
                       "signup link and try again.",
             "code": "unknown_shelter"}, status=400)
    ShelterVolunteer.objects.update_or_create(
        shelter=shelter, family=family,
        defaults={"is_active": True, "eligible": True,
                  "preferred": True,
                  "source": ShelterVolunteer.Source.SELF,
                  "added_by": request.user})
    family.preferred_shelter = shelter
    family.save(update_fields=["preferred_shelter", "updated_at"])
    return None


def _payload_is_minor(data, instance=None):
    """True when the payload (or existing member) marks a child
    under 18: explicit flag, or a date of birth under 18."""
    flag = data.get("is_minor_override",
                    getattr(instance, "is_minor_override", None))
    if flag:
        return True
    dob = data.get("date_of_birth",
                   getattr(instance, "date_of_birth", None))
    if dob:
        from datetime import date as _date

        from django.utils import timezone as _tz

        if isinstance(dob, str):
            try:
                dob = _date.fromisoformat(dob.strip())
            except ValueError:
                return False
        today = _tz.localdate()
        age = today.year - dob.year - (
            (today.month, today.day) < (dob.month, dob.day))
        return age < 18
    return bool(getattr(instance, "is_minor", False))


def _mark_detail_verification(member, request_user, changed_fields):
    """DOB is verified only when the person themselves
    supplies/confirms them. A family member editing someone else
    (spouse/child) leaves the values unverified, as does any
    supervisor-supplied value; claiming via OTP verifies phone only.
    """
    if not changed_fields:
        return
    is_self = member.user_id is not None and member.user_id == request_user.id
    for field in changed_fields:
        setattr(member, _DETAIL_FIELDS[field], bool(is_self))
    member.profile_details_source = "self" if is_self else "family"
    member.save(update_fields=[*_DETAIL_FIELDS.values(),
                               "profile_details_source", "updated_at"])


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
        # Placeholder names are refused everywhere they can be typed,
        # including here: without this, an auto-created "My family"
        # following a signup link joined the program under the
        # placeholder instead of being prompted for the real name
        # (the mobile guard alone is not the enforcement).
        if "name" in request.data and is_placeholder_family_name(
                request.data.get("name")):
            return Response(
                {"name": ["Please enter your real family name (for "
                          "example \"Sharma family\"), so thank-you "
                          "posts do not say \"My family\"."]},
                status=400)
        primary_name = str(
            request.data.get("primary_name") or "").strip()
        if primary_name and is_placeholder_person_name(primary_name):
            return Response(
                {"primary_name": ["Please enter your real name, so "
                                  "thank-you posts can name you."]},
                status=400)
        existing = get_user_family(request.user)
        if existing is not None and is_placeholder_family_name(
                existing.name) and not is_placeholder_family_name(
                request.data.get("name")):
            # OTP signup auto-created a one-person "My family";
            # onboarding now supplies the real name. Rename that
            # family (and the placeholder primary member) instead
            # of erroring/duplicating, then fall through to the
            # program-join handling below.
            existing.name = str(request.data["name"]).strip()[:160]
            existing.save(update_fields=["name", "updated_at"])
            primary_name = str(
                request.data.get("primary_name") or "").strip()
            member = getattr(request.user, "family_member", None)
            if primary_name and not is_placeholder_person_name(
                    primary_name):
                if member is not None and is_placeholder_person_name(
                        member.name):
                    member.name = primary_name[:120]
                    member.save(update_fields=["name", "updated_at"])
                if is_placeholder_person_name(request.user.name):
                    request.user.name = primary_name[:120]
                    request.user.save(
                        update_fields=["name", "updated_at"])
            if not request.data.get("program_slug"):
                return Response(
                    FamilySerializer(
                        existing, context={"request": request}).data,
                    status=200)
        if existing is not None:
            # Claimed/existing family following another program's
            # signup link: join that program with the SAME family
            # (history preserved) instead of erroring or duplicating.
            if request.data.get("program_slug"):
                from apps.programs.models import Program, ProgramMembership

                program = Program.objects.filter(
                    slug=request.data["program_slug"], is_active=True).first()
                if program is None:
                    return Response({"detail": "We could not find the Annalakshmi group in "
                                     "that signup link. Check the link and try again.",
                                     "code": "unknown_program"}, status=400)
                ProgramMembership.objects.update_or_create(
                    program=program, family=existing,
                    defaults={"status": ProgramMembership.Status.ACTIVE,
                              "joined_via": "signup_link",
                              "added_by": request.user})
                shelter_err = _join_shelter_from_signup(
                    request, existing, program)
                if shelter_err is not None:
                    return shelter_err
                data = FamilySerializer(
                    existing, context={"request": request}).data
                data["joined_program_slug"] = program.slug
                return Response(data, status=200)
            return Response({"detail": "Your family is already registered. "
                                       "You can update it from your family profile."}, status=400)
        if request.data.get("program_slug"):
            from apps.programs.models import Program as _Program
            if not _Program.objects.filter(
                    slug=request.data["program_slug"], is_active=True).exists():
                return Response(
                    {"detail": "We could not find the Annalakshmi group in "
                               "that signup link. Check the link and try again.",
                     "code": "unknown_program"}, status=400)
        data = {k: v for k, v in request.data.items()
                if k not in ("program_slug", "shelter_slug",
                             "shelter_id")}
        serializer = FamilySerializer(data=data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        family = serializer.save(created_by=request.user)
        # Signup links carry the program: joining a shelter joins its
        # program. Explicit program_slug wins; preferred shelter's
        # program is next; otherwise the default program.
        from apps.programs.models import (
            Program,
            ProgramMembership,
            get_default_program,
        )

        program = None
        if request.data.get("program_slug"):
            program = Program.objects.filter(
                slug=request.data["program_slug"], is_active=True).first()
        if program is None and family.preferred_shelter_id:
            program = family.preferred_shelter.program
        program = program or get_default_program()
        ProgramMembership.objects.update_or_create(
            program=program, family=family,
            defaults={"status": ProgramMembership.Status.ACTIVE,
                      "joined_via": "signup_link", "added_by": request.user})
        # Self-registration after WhatsApp OTP = confirmed opt-in.
        from apps.communications.models import WhatsAppOptIn
        from apps.communications.optin import ensure_opt_in

        shelter_err = _join_shelter_from_signup(request, family, program)
        if shelter_err is not None:
            return shelter_err
        if family.preferred_shelter_id and not (
                request.data.get("shelter_slug")
                or request.data.get("shelter_id")):
            # Preferred shelter picked during registration is also a
            # shelter join (mapping), not just a hint.
            from apps.shelters.models import ShelterVolunteer

            ShelterVolunteer.objects.update_or_create(
                shelter=family.preferred_shelter, family=family,
                defaults={"is_active": True, "eligible": True,
                          "preferred": True,
                          "source": ShelterVolunteer.Source.SELF,
                          "added_by": request.user})
        ensure_opt_in(
            program, family, status=WhatsAppOptIn.Status.CONFIRMED,
            basis="Registered via the app after WhatsApp OTP verification",
            source="signup", recorded_by=request.user,
            volunteer_action=bool(
                request.data.get("whatsapp_opt_in_consent")))
        # The creator becomes the primary member, phone already OTP-verified.
        primary_name = str(request.data.get("primary_name") or "").strip()
        if is_placeholder_person_name(primary_name):
            primary_name = "" if is_placeholder_person_name(
                request.user.name) else request.user.name
        FamilyMember.objects.create(
            family=family, user=request.user,
            name=primary_name or family.name,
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
                                       "or continue on your own and cook together with another family."},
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
        data.pop("confirm_merge", None)
        if isinstance(data.get("phone"), str):
            data["phone"] = data["phone"].strip()
        phone_stripped_for_minor = False
        if _payload_is_minor(data) and (data.get("phone")
                                        or data.get("whatsapp_id")):
            # Children under 18 never carry a phone/username, and a
            # minor's number must never trigger a family merge.
            data["phone"] = ""
            data["whatsapp_id"] = ""
            phone_stripped_for_minor = True
        if data.get("phone"):
            data["phone"] = normalize_phone(data["phone"])
            merged = self._merge_existing(request, fam, data)
            if merged is not None:
                return merged
        serializer = FamilyMemberSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        member = serializer.save(family=fam)
        if member.phone and not member.is_minor:
            # Added adult verifies own number by OTP login (claim);
            # invite tells them, phone stays unverified until then.
            self._notify_merged(request, fam, member)
        _mark_detail_verification(
            member, request.user,
            [f for f in _DETAIL_FIELDS if data.get(f)])
        self._save_consents(member, request.data.get("consents"))
        payload = FamilyMemberSerializer(member).data
        if phone_stripped_for_minor:
            payload["phone_stripped_for_minor"] = True
            payload["detail"] = (
                "Children under 18 are kept private, so no phone "
                "number was stored for them.")
        return Response(payload, status=201)

    def _merge_existing(self, request, fam, data):
        """Kamal rule: adding a number that already exists (volunteer
        record, login user, another family) merges into ONE family.

        Returns a Response when the number already exists, else None
        (caller creates a fresh member). Re-adding a number already
        in this family is idempotent.
        """
        from apps.accounts.models import User

        from .merge import merge_families

        phone = data["phone"]
        existing = FamilyMember.objects.filter(phone=phone).select_related(
            "family").first()
        user = User.objects.filter(phone=phone).first()
        if existing is not None and existing.family_id == fam.id:
            payload = FamilyMemberSerializer(existing).data
            payload.update({"merged": False, "already_member": True})
            return Response(payload, status=200)
        confirmed = request.data.get("confirm_merge") in (
            True, "true", "True", "1", 1)
        if (existing is not None or user is not None) and not confirmed:
            # Never merge silently: the person adding must confirm
            # that two records become one family first.
            from apps.core.utils import display_name

            if existing is not None:
                who = display_name(existing.family.name)
                detail = (
                    f"That number already belongs to {who}. Adding it "
                    "here combines both families into one, with "
                    "history and service together. Confirm to merge, "
                    "or leave the number blank.")
            else:
                who = display_name(user.name or "someone")
                detail = (
                    f"That number already has an Annalakshmi login "
                    f"({who}). Adding it here links that login to "
                    "your family. Confirm to continue, or leave the "
                    "number blank.")
            return Response(
                {"detail": detail, "code": "needs_merge_confirm",
                 "needs_merge_confirm": True}, status=409)
        if existing is not None:
            counts = merge_families(fam, existing.family,
                                    actor=request.user)
            member = FamilyMember.objects.get(phone=phone, family=fam)
            if data.get("relationship"):
                member.relationship = data["relationship"]
                member.save(update_fields=["relationship", "updated_at"])
            self._save_consents(member, request.data.get("consents"))
            self._notify_merged(request, fam, member)
            payload = FamilyMemberSerializer(member).data
            payload.update({"merged": True, "already_member": False,
                            "merge": counts})
            return Response(payload, status=200)
        if user is not None:
            # Login user with no volunteer record yet: link them as a
            # member of this family instead of duplicating identity.
            member = FamilyMember.objects.create(
                family=fam, user=user,
                name=data.get("name") or user.name or phone,
                relationship=data.get("relationship") or "other",
                phone=phone, phone_verified=bool(user.phone_verified_at))
            self._save_consents(member, request.data.get("consents"))
            self._notify_merged(request, fam, member)
            payload = FamilyMemberSerializer(member).data
            payload.update({"merged": True, "already_member": False,
                            "linked_existing_user": True})
            return Response(payload, status=200)
        return None

    @staticmethod
    def _notify_merged(request, fam, member):
        """Tell the merged person (logged/console until WhatsApp
        connects). Minimal safeguard; consents are never widened."""
        if member.is_minor or not member.phone:
            return
        try:
            send_whatsapp(
                member.phone, settings.WHATSAPP_FAMILY_INVITE_TEMPLATE,
                body=(f"Namaste {member.name}! You were added to "
                      f"{fam.name} on the Annalakshmi app, and your "
                      "past service now counts with the family. "
                      "Sign in with this mobile number to see it."),
                payload={"template_params": [first_name(member.name),
                                             first_name(fam.name)],
                         "button_payloads": [
                             button_payload("family_invite", a, member.id)
                             for a in ("confirm", "stop")]},
                reference_type="family_member", reference_id=member.id,
                template_kind="family_invite")
        except Exception:
            pass  # notification failure never blocks the merge

    @staticmethod
    def _save_consents(member, consents):
        # Children under 18: birthday/tagging/photo permission is never switched on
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
        data.pop("confirm_merge", None)
        if _payload_is_minor(data, instance=member):
            # Becoming/being a minor strips phone + username.
            if data.get("phone") or member.phone:
                data["phone"] = ""
            data["whatsapp_id"] = ""
        if data.get("phone"):
            data["phone"] = normalize_phone(data["phone"])
            if data["phone"] != member.phone:
                if member.user_id is not None:
                    # A linked member's phone is their login identity:
                    # only the OTP-verified phone-change flow moves it.
                    return Response(
                        {"detail": "This member signs in with that "
                                   "number. Use the verified phone-change "
                                   "flow (POST me/phone-change/request/) "
                                   "to change it.",
                         "code": "use_phone_change"}, status=400)
                clash = _phone_clash_response(
                    data["phone"], member.family, exclude_member=member)
                if clash is not None:
                    return clash
                member.phone_verified = False
        if ("phone" in data and not data.get("phone") and member.phone
                and not member.family.members.exclude(pk=member.pk)
                .exclude(phone="").exists()):
            return Response(
                {"detail": "A family must have at least one number."},
                status=400)
        before = {f: getattr(member, f) for f in _DETAIL_FIELDS}
        serializer = FamilyMemberSerializer(member, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        member.refresh_from_db()
        _mark_detail_verification(
            member, request.user,
            [f for f in _DETAIL_FIELDS
             if f in data and str(getattr(member, f) or "")
             != str(before[f] or "")])
        FamilyMemberListCreateView._save_consents(member, request.data.get("consents"))
        member.refresh_from_db()
        return Response(FamilyMemberSerializer(member).data)

    def delete(self, request, member_id):
        member = self._member(request, member_id)
        if member is None:
            return Response({"detail": "No family yet."}, status=404)
        if member.is_primary:
            return Response({"detail": "The primary member cannot be removed."}, status=400)
        if (member.phone and not member.family.members.exclude(pk=member.pk)
                .exclude(phone="").exists()):
            return Response(
                {"detail": "A family must have at least one number."},
                status=400)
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
            return Response({"detail": "Children under 18 do not get their own login."}, status=400)
        if not member.phone:
            return Response({"detail": "Add this member's mobile number first."}, status=400)
        from apps.programs.models import ProgramMembership

        membership = fam.program_memberships.filter(
            status=ProgramMembership.Status.ACTIVE).select_related(
            "program").first()
        program = membership.program if membership else None
        from apps.communications.optin import is_suppressed

        if is_suppressed(member.phone, program):
            return Response(
                {"detail": "This number opted out of WhatsApp messages "
                           "(STOP). They must reply START before invites "
                           "can be sent.", "code": "opted_out"}, status=409)
        signup_url = program.signup_url() if program else settings.PUBLIC_SIGNUP_URL
        send_whatsapp(
            member.phone, settings.WHATSAPP_FAMILY_INVITE_TEMPLATE,
            body=f"Namaste {member.name}! {fam.name} added you on the Annalakshmi app. "
                 f"Sign in with this mobile number to verify: {signup_url}",
            payload={"template_params": [first_name(member.name),
                                         first_name(fam.name)],
                     "button_payloads": [
                         button_payload("family_invite", a, member.id)
                         for a in ("confirm", "stop")]},
            reference_type="family_member", reference_id=member.id,
            program=program, template_kind="family_invite")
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


class MemberConfirmDetailsView(APIView):
    """POST families/me/members/{id}/confirm-details/

    The person confirms their OWN profile details after claiming:
    {confirm: ["date_of_birth"]} marks
    existing (e.g. supervisor-supplied) values verified, and/or new
    values may be supplied in the same call. Only the member linked
    to the signed-in user can confirm their own details — nobody can
    verify someone else's DOB. Until confirmed, birthday logic
    skips the value.
    """

    serializer_class = FamilyMemberSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request, member_id):
        fam = _own_family_or_404(request)
        if fam is None:
            return Response({"detail": "No family yet."}, status=404)
        member = get_object_or_404(FamilyMember, pk=member_id, family=fam)
        if member.user_id != request.user.id:
            return Response(
                {"detail": "Only the person themselves can confirm "
                           "their own details, after signing in with "
                           "their phone number so we can match them to "
                           "their record.",
                 "code": "not_own_record"}, status=403)
        data = {f: request.data[f] for f in _DETAIL_FIELDS
                if f in request.data}
        if data:
            serializer = FamilyMemberSerializer(member, data=data,
                                                partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            member.refresh_from_db()
        confirm = request.data.get("confirm") or []
        if isinstance(confirm, str):
            confirm = [confirm]
        confirmed = []
        for field in confirm:
            if field in _DETAIL_FIELDS and getattr(member, field):
                setattr(member, _DETAIL_FIELDS[field], True)
                confirmed.append(field)
        for field in data:
            if getattr(member, field):
                setattr(member, _DETAIL_FIELDS[field], True)
                if field not in confirmed:
                    confirmed.append(field)
        if confirmed:
            member.profile_details_source = "self"
            member.save(update_fields=[*_DETAIL_FIELDS.values(),
                                       "profile_details_source",
                                       "updated_at"])
        member.refresh_from_db()
        payload = FamilyMemberSerializer(member).data
        payload["confirmed_fields"] = confirmed
        return Response(payload)
