from django.conf import settings
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import UserSerializer
from .services import (
    OTPError,
    request_otp,
    request_phone_change,
    resolve_user_program,
    verify_otp_detailed,
    verify_phone_change,
)


def staging_code_shown(program=None):
    """True only in staging with WHATSAPP_PROVIDER=console set
    explicitly (issue #144: an unresolved per-program provider in
    staging fails the send instead of showing a code).

    Kamal, Dec 20, 2026: while WhatsApp was not connected, staging
    showed/prefilled the login code for every user. Once the cloud
    provider (env account) or a program WhatsApp channel is active,
    the code goes only to the phone on WhatsApp: never return it in
    the API response, or anyone with the staging link could sign in
    as any number. Production and local (non-DEBUG) never return a
    code in the response either.
    """
    if getattr(settings, "APP_ENVIRONMENT", "") != "staging":
        return False
    from apps.communications.resolution import resolve_whatsapp

    return resolve_whatsapp(program).source == "console"


def _otp_throttled(request, phone):
    from .throttle import otp_rate_limited

    if otp_rate_limited(request, phone):
        return Response(
            {"detail": "Too many code requests. Please wait and try again.",
             "code": "otp_rate_limited",
             "retry_after": settings.OTP_IP_THROTTLE_WINDOW_SECONDS},
            status=429)
    return None


def _otp_error_response(exc):
    data = {"detail": exc.message}
    if exc.code:
        data["code"] = exc.code
    if exc.retry_after:
        data["retry_after"] = exc.retry_after
    return Response(data, status=exc.status)


class OTPRequestView(APIView):
    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        phone = request.data.get("phone", "")
        if not phone:
            return Response({"detail": "phone is required."}, status=400)
        program = None
        if request.data.get("program_slug"):
            from apps.programs.models import Program

            program = Program.objects.filter(
                slug=request.data["program_slug"], is_active=True).first()
        from apps.core.release import beta_gate_error

        gate = beta_gate_error(phone, program)
        if gate:
            return Response({"detail": gate[0], "code": gate[1]},
                            status=403)
        throttled = _otp_throttled(request, phone)
        if throttled:
            return throttled
        try:
            challenge, code = request_otp(phone, program=program)
        except OTPError as exc:
            return _otp_error_response(exc)
        data = {"detail": "Code sent on WhatsApp.", "phone": challenge.phone,
                "expires_in_minutes": settings.OTP_EXPIRY_MINUTES}
        from apps.core.utils import is_test_number
        if is_test_number(challenge.phone, program):
            data["is_test_number"] = True
            data["test_code"] = code
            data["detail"] = (
                "Test number: no WhatsApp message was sent. "
                "Use the prefilled code.")
        if settings.DEBUG:
            # Local testing only. Never present when DEBUG is off.
            data["dev_code"] = code
        if staging_code_shown(program):
            data["staging_demo_code"] = code
            data["detail"] = (
                "Staging only: no WhatsApp message was sent. "
                "Use the code shown in the app.")
        return Response(data, status=status.HTTP_200_OK)


class OTPVerifyView(APIView):
    """Verify OTP; claim a phone-only volunteer record with this phone.

    Optional program_slug (signup link): a claimed or existing
    family also joins that program (same family, history
    preserved). A legacy shelter_slug is accepted and ignored:
    signup never maps a family to a shelter. Response flags:
    claimed_volunteer_record (record was
    linked by this sign-in), claim_conflict (record exists but could
    not be safely claimed; flagged for a supervisor, no merge),
    family_id, joined_program_slug.
    """

    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        phone, code = request.data.get("phone", ""), request.data.get("code", "")
        if not phone or not code:
            return Response({"detail": "phone and code are required."}, status=400)
        program = None
        if request.data.get("program_slug"):
            from apps.programs.models import Program

            program = Program.objects.filter(
                slug=request.data["program_slug"], is_active=True).first()
            if program is None:
                return Response({"detail": "Unknown program.",
                                 "code": "unknown_program"}, status=400)
        from apps.core.release import beta_gate_error

        gate = beta_gate_error(phone, program)
        if gate:
            return Response({"detail": gate[0], "code": gate[1]},
                            status=403)
        throttled = _otp_throttled(request, phone)
        if throttled:
            return throttled
        try:
            result = verify_otp_detailed(
                phone, code, program=program,
                shelter_slug=request.data.get("shelter_slug") or None,
                signup_name=str(request.data.get("name", "")),
                whatsapp_opt_in_consent=bool(
                    request.data.get("whatsapp_opt_in_consent")))
        except OTPError as exc:
            return _otp_error_response(exc)
        return Response({
            "token": result["token"].key,
            "user": UserSerializer(result["user"],
                           context={"request": request}).data,
            "is_new_user": result["created"],
            "claimed_volunteer_record": result["claimed_volunteer_record"],
            "claim_conflict": result["claim_conflict"],
            "family_id": result["family_id"],
            "joined_program_slug": result["joined_program_slug"],
        })


class MeView(APIView):
    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user,
                           context={"request": request}).data)

    def patch(self, request):
        name = request.data.get("name")
        if name is not None:
            from apps.core.utils import is_placeholder_person_name

            if is_placeholder_person_name(name):
                return Response(
                    {"detail": "Please enter your real name, so "
                               "thank-you posts can name you."},
                    status=400)
            request.user.name = str(name).strip()[:120]
            request.user.save(update_fields=["name", "updated_at"])
        if "show_test_families" in request.data:
            value = request.data["show_test_families"]
            if value is not None and not isinstance(value, bool):
                return Response(
                    {"detail": "show_test_families must be true, "
                               "false, or null (auto)."}, status=400)
            request.user.show_test_families = value
            request.user.save(
                update_fields=["show_test_families", "updated_at"])
        return Response(UserSerializer(request.user,
                           context={"request": request}).data)



class MyProfilePictureView(APIView):
    """POST/DELETE me/profile-picture/ — optional adult upload,
    shown as the in-app bubble to signed-in volunteers.

    Never asked at signup. The picture is serialized only back to
    the signed-in adult themself (auth/me); it is not in volunteer
    lists, party cards, or thank-you posts. Minors have no login;
    if a linked member record is a minor, refuse. Replacing or
    removing deletes the old file so no orphan copies linger.
    """

    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    MAX_BYTES = 5 * 1024 * 1024
    ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}

    def _minor_blocked(self, request):
        member = getattr(request.user, "family_member", None)
        return bool(member is not None and member.is_minor)

    def post(self, request):
        if self._minor_blocked(request):
            return Response(
                {"detail": "Profile pictures are for adult accounts.",
                 "code": "minor_profile_picture"}, status=403)
        upload = request.FILES.get("image")
        if upload is None:
            return Response(
                {"detail": "Pick a picture first."}, status=400)
        if upload.size > self.MAX_BYTES:
            return Response(
                {"detail": "That picture is over 5 MB. "
                           "Pick a smaller one."}, status=400)
        if upload.content_type not in self.ALLOWED_TYPES:
            return Response(
                {"detail": "Pick a JPG, PNG or WebP picture."},
                status=400)
        # Verify it really is an image, not just named like one.
        try:
            from PIL import Image

            image = Image.open(upload)
            image.verify()
            upload.seek(0)
        except Exception:
            return Response(
                {"detail": "That file is not a readable picture."},
                status=400)
        old_name = request.user.profile_picture.name \
            if request.user.profile_picture else ""
        request.user.profile_picture = upload
        request.user.save(update_fields=["profile_picture", "updated_at"])
        if old_name and old_name != request.user.profile_picture.name:
            request.user.profile_picture.storage.delete(old_name)
        return Response(
            UserSerializer(request.user,
                           context={"request": request}).data)

    def delete(self, request):
        old_name = request.user.profile_picture.name \
            if request.user.profile_picture else ""
        if old_name:
            request.user.profile_picture = None
            request.user.save(
                update_fields=["profile_picture", "updated_at"])
            from django.core.files.storage import default_storage

            default_storage.delete(old_name)
        return Response(
            UserSerializer(request.user,
                           context={"request": request}).data)


class MyHistoryView(APIView):
    """GET me/history/?program=<slug> — own shifts/offers/service
    records/awards across every program the family belongs to."""

    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.core.permissions import get_user_family
        from apps.programs.services import my_history

        return Response(my_history(
            get_user_family(request.user),
            program_slug=request.query_params.get("program") or None,
            user=request.user))


class PhoneChangeRequestView(APIView):
    """POST me/phone-change/request/ {new_phone, program_slug?}

    Sends a WhatsApp OTP to the NEW number (console provider in dev).
    Nothing switches until the code is verified. 409 with a clear
    `code` if the number belongs to another account or volunteer
    record (never a silent merge).
    """

    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request):
        new_phone = request.data.get("new_phone", "")
        if not new_phone:
            return Response({"detail": "new_phone is required."}, status=400)
        try:
            program = resolve_user_program(
                request.user, request.data.get("program_slug") or None)
            challenge, code = request_phone_change(
                request.user, new_phone, program=program)
        except OTPError as exc:
            return _otp_error_response(exc)
        data = {"detail": "Code sent on WhatsApp to your new number.",
                "new_phone": challenge.phone,
                "expires_in_minutes": settings.OTP_EXPIRY_MINUTES}
        from apps.core.utils import is_test_number
        if is_test_number(challenge.phone, program):
            data["is_test_number"] = True
            data["test_code"] = code
            data["detail"] = (
                "Test number: no WhatsApp message was sent. "
                "Use the prefilled code.")
        if settings.DEBUG:
            data["dev_code"] = code
        if staging_code_shown(program):
            # Same staging rule as login: only while no real
            # WhatsApp provider sends, show/prefill the code and
            # say so honestly instead of claiming a message was sent.
            # With the cloud provider the detail above stands:
            # "Code sent on WhatsApp to your new number."
            data["staging_demo_code"] = code
            data["detail"] = (
                "Staging only: no WhatsApp message was sent. "
                "Use the code shown in the app.")
        return Response(data)


class PhoneChangeVerifyView(APIView):
    """POST me/phone-change/verify/ {code, program_slug?}

    Switches the login + family contact phone, revokes outstanding
    action links, and audit-logs the change. History, memberships and
    assignments are unchanged; the old number no longer signs in to
    this account.
    """

    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request):
        code = request.data.get("code", "")
        if not code:
            return Response({"detail": "code is required."}, status=400)
        try:
            program = resolve_user_program(
                request.user, request.data.get("program_slug") or None)
            result = verify_phone_change(request.user, code, program=program)
        except OTPError as exc:
            return _otp_error_response(exc)
        return Response({
            "detail": "Your number has been updated.",
            "old_phone": result["old_phone"],
            "phone": result["new_phone"],
            "revoked_action_links": result["revoked_action_links"],
            "user": UserSerializer(request.user,
                           context={"request": request}).data,
        })
