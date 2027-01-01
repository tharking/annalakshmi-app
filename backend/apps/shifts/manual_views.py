"""POST programs/{slug}/signups/manual/ — organizer records a
Signup arranged outside the app (Kamal, Jan 1 2027)."""
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.programs.models import Program
from apps.programs.permissions import (
    can_access_program,
    can_coordinate_program,
)

from .manual_record import ManualRecordError, record_manual_signup


class ManualSignupRecordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, slug):
        program = get_object_or_404(Program, slug=slug, is_active=True)
        if not can_access_program(request.user, program):
            raise Http404("Program not found.")
        if not can_coordinate_program(request.user, program):
            return Response(
                {"detail": "Only an organizer of this program can "
                           "record a Signup manually."}, status=403)
        try:
            result = record_manual_signup(program, request.data, request)
        except ManualRecordError as exc:
            body = {"detail": exc.detail}
            if exc.code:
                body["code"] = exc.code
            return Response(body, status=exc.status)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(result, status=201)
