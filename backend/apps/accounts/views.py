from django.conf import settings
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import UserSerializer
from .services import OTPError, request_otp, verify_otp


class OTPRequestView(APIView):
    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        phone = request.data.get("phone", "")
        if not phone:
            return Response({"detail": "phone is required."}, status=400)
        try:
            challenge, code = request_otp(phone)
        except OTPError as exc:
            data = {"detail": exc.message}
            if exc.retry_after:
                data["retry_after"] = exc.retry_after
            return Response(data, status=exc.status)
        data = {"detail": "Code sent on WhatsApp.", "phone": challenge.phone,
                "expires_in_minutes": settings.OTP_EXPIRY_MINUTES}
        if settings.DEBUG:
            # Local testing only. Never present when DEBUG is off.
            data["dev_code"] = code
        return Response(data, status=status.HTTP_200_OK)


class OTPVerifyView(APIView):
    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        phone, code = request.data.get("phone", ""), request.data.get("code", "")
        if not phone or not code:
            return Response({"detail": "phone and code are required."}, status=400)
        try:
            user, token, created = verify_otp(phone, code)
        except OTPError as exc:
            return Response({"detail": exc.message}, status=exc.status)
        return Response({"token": token.key, "user": UserSerializer(user).data,
                         "is_new_user": created})


class MeView(APIView):
    serializer_class = UserSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        name = request.data.get("name")
        if name is not None:
            request.user.name = str(name)[:120]
            request.user.save(update_fields=["name", "updated_at"])
        return Response(UserSerializer(request.user).data)
