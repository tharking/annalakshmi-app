from django.shortcuts import get_object_or_404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import is_coordinator
from apps.programs.models import Program, get_default_program
from apps.programs.permissions import can_coordinate_program, user_program_ids

from . import services
from .models import ImportBatch
from .serializers import ImportBatchSerializer


class ImportCreateView(APIView):
    serializer_class = ImportBatchSerializer  # for OpenAPI schema
    """POST imports/ — multipart CSV file field `file`, or JSON {rows: [...]}.
    Coordinator only. Returns the preview (matched/duplicate/conflict)."""

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        upload = request.FILES.get("file")
        if upload:
            rows = services.parse_rows(file_obj=upload)
            filename = upload.name
        elif isinstance(request.data.get("rows"), list):
            rows = services.parse_rows(rows=request.data["rows"])
            filename = request.data.get("filename", "pasted-rows.json")
        else:
            return Response({"detail": "Upload a CSV as `file` or send JSON {rows: [...]}."},
                            status=400)
        program = get_default_program()
        if request.data.get("program_slug"):
            program = get_object_or_404(Program, slug=request.data["program_slug"])
        if not can_coordinate_program(request.user, program):
            return Response({"detail": "Not your program."}, status=403)
        batch = services.create_import(request.user, rows, filename=filename,
                                       program=program)
        return Response(ImportBatchSerializer(batch).data, status=201)


class ImportPreviewView(APIView):
    serializer_class = ImportBatchSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request, batch_id):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        batch = get_object_or_404(ImportBatch, pk=batch_id)
        ids = user_program_ids(request.user)
        if ids is not None and batch.program_id not in ids:
            from django.http import Http404

            raise Http404("Import not found.")
        return Response(ImportBatchSerializer(batch).data)


class ImportApproveView(APIView):
    serializer_class = ImportBatchSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request, batch_id):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        batch = get_object_or_404(ImportBatch, pk=batch_id)
        if batch.program_id and not can_coordinate_program(
                request.user, batch.program):
            return Response({"detail": "Not your program."}, status=403)
        if batch.status == ImportBatch.Status.APPROVED:
            return Response({"detail": "This import was already approved."}, status=400)
        batch = services.approve_import(batch)
        return Response(ImportBatchSerializer(batch).data)
