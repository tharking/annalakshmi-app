from django.shortcuts import get_object_or_404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import is_coordinator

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
        batch = services.create_import(request.user, rows, filename=filename)
        return Response(ImportBatchSerializer(batch).data, status=201)


class ImportPreviewView(APIView):
    serializer_class = ImportBatchSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def get(self, request, batch_id):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        batch = get_object_or_404(ImportBatch, pk=batch_id)
        return Response(ImportBatchSerializer(batch).data)


class ImportApproveView(APIView):
    serializer_class = ImportBatchSerializer  # for OpenAPI schema
    permission_classes = [IsAuthenticated]

    def post(self, request, batch_id):
        if not is_coordinator(request.user):
            return Response({"detail": "Coordinator or admin access required."}, status=403)
        batch = get_object_or_404(ImportBatch, pk=batch_id)
        if batch.status == ImportBatch.Status.APPROVED:
            return Response({"detail": "This import was already approved."}, status=400)
        batch = services.approve_import(batch)
        return Response(ImportBatchSerializer(batch).data)
