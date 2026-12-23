"""Staff-only operator API endpoints.

POST /api/v1/admin/import-real-data/ — multipart zip upload running
the same import as the ``import_real_data`` management command, for
platforms without shell access (Railway staging) where pasting a
base64 env var is impractical. The zip is uploaded directly from
the operator's machine with a staff token; CSV contents are never
committed, logged, or echoed back — the response is counts only.
"""
import io
import logging
import re
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from drf_spectacular.utils import OpenApiTypes, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)

_FILES = ("volunteers", "organizers", "services")
_MAX_ZIP_BYTES = 10 * 1024 * 1024
_MAX_MEMBER_BYTES = 5 * 1024 * 1024
_COUNT_LINE = re.compile(r"^\s{2}([a-z_]+)=(\d+)\s*$", re.MULTILINE)
_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off", ""}


class IsStaffOrSuperuser(BasePermission):
    """Django staff/superuser only — organizers do not qualify."""

    message = "Staff access required."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated
                    and (user.is_staff or user.is_superuser))


def _parse_bool(value, field):
    """Strict form boolean; returns None for an unrecognised value."""
    if isinstance(value, bool):
        return value
    normalized = str(value or "").strip().lower()
    if normalized in _TRUE:
        return True
    if normalized in _FALSE:
        return False
    return None


def _extract_csvs(upload):
    """Validate the uploaded zip; return {name: bytes} or an error str.

    Only volunteers.csv / organizers.csv / services.csv (any subset,
    matched by basename) are read. Size caps guard against zip
    bombs; member paths are never written to disk as-is.
    """
    if upload.size > _MAX_ZIP_BYTES:
        return None, "Zip file is too large."
    try:
        archive = zipfile.ZipFile(io.BytesIO(upload.read()))
    except zipfile.BadZipFile:
        return None, "Uploaded file is not a zip."
    found = {}
    for info in archive.infolist():
        basename = Path(info.filename).name.lower()
        stem = basename[:-4] if basename.endswith(".csv") else None
        if stem not in _FILES or info.is_dir():
            continue
        if stem in found:
            return None, f"Zip contains {basename} more than once."
        if info.file_size > _MAX_MEMBER_BYTES:
            return None, f"{basename} is too large."
        found[stem] = archive.read(info)
    if not found:
        return None, ("Zip contains none of volunteers.csv / "
                      "organizers.csv / services.csv.")
    return found, None


class ImportRealDataView(APIView):
    """Run import_real_data from an uploaded zip. Counts only out.

    Multipart fields: ``file`` (zip), ``mode`` = dry-run|run
    (default dry-run), ``replace_demo`` bool, ``program`` slug
    (optional), ``confirm_production`` bool (required when
    APP_ENVIRONMENT=production, mirroring the command).
    """

    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        request=inline_serializer("ImportRealDataUpload", fields={
            "file": serializers.FileField(),
            "mode": serializers.ChoiceField(
                choices=["dry-run", "run"], required=False),
            "replace_demo": serializers.BooleanField(required=False),
            "program": serializers.CharField(required=False),
            "confirm_production": serializers.BooleanField(required=False),
        }),
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT,
                   403: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response(
                {"detail": "mode must be 'dry-run' or 'run'."}, status=400)
        replace_demo = _parse_bool(request.data.get("replace_demo"),
                                   "replace_demo")
        confirm_production = _parse_bool(
            request.data.get("confirm_production"), "confirm_production")
        if replace_demo is None or confirm_production is None:
            return Response(
                {"detail": "replace_demo / confirm_production must be "
                           "true or false."}, status=400)
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not confirm_production:
            return Response(
                {"detail": "Refusing to import in production without "
                           "confirm_production=true. Dry-run first."},
                status=403)
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"detail": "Multipart 'file' zip is required."},
                            status=400)
        csvs, error = _extract_csvs(upload)
        if error:
            return Response({"detail": error}, status=400)

        kwargs = {"replace_demo": replace_demo,
                  "dry_run": mode == "dry-run",
                  "confirm_production": confirm_production}
        program = str(request.data.get("program") or "").strip()
        if program:
            kwargs["program"] = program
        out = io.StringIO()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for name, blob in csvs.items():
                    path = Path(tmp) / f"{name}.csv"
                    path.write_bytes(blob)
                    kwargs[name] = str(path)
                call_command("import_real_data", stdout=out, **kwargs)
        except CommandError:
            counts = {key: int(value)
                      for key, value in _COUNT_LINE.findall(out.getvalue())}
            # Counts only: row-error text (names, shelters) and file
            # paths never leave the server.
            logger.warning(
                "import_real_data_api failed user=%s mode=%s files=%s "
                "errors=%s", request.user.pk, mode, sorted(csvs),
                counts.get("errors"))
            return Response(
                {"detail": "Import failed; nothing was written. "
                           "Check the CSVs and retry.",
                 "mode": mode, "files": sorted(csvs), "counts": counts},
                status=400)
        counts = {key: int(value)
                  for key, value in _COUNT_LINE.findall(out.getvalue())}
        logger.info(
            "import_real_data_api user=%s mode=%s files=%s "
            "replace_demo=%s counts=%s", request.user.pk, mode,
            sorted(csvs), replace_demo, counts)
        return Response({
            "mode": mode,
            "environment": environment,
            "files": sorted(csvs),
            "replace_demo": replace_demo,
            "counts": counts,
        })


class CleanupNamesView(APIView):
    """Run cleanup_names. Counts only out.

    Multipart fields: ``mode`` = dry-run|run (default dry-run),
    optional ``file`` CSV (phone,resolved_name) with names resolved
    from WhatsApp contacts/roster for phone-as-name records,
    ``program`` slug, ``confirm_production`` bool.
    """

    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        request=inline_serializer("CleanupNamesUpload", fields={
            "file": serializers.FileField(required=False),
            "mode": serializers.ChoiceField(
                choices=["dry-run", "run"], required=False),
            "program": serializers.CharField(required=False),
            "confirm_production": serializers.BooleanField(required=False),
        }),
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT,
                   403: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response(
                {"detail": "mode must be 'dry-run' or 'run'."}, status=400)
        confirm_production = _parse_bool(
            request.data.get("confirm_production"), "confirm_production")
        if confirm_production is None:
            return Response(
                {"detail": "confirm_production must be true or false."},
                status=400)
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not confirm_production:
            return Response(
                {"detail": "Refusing cleanup in production without "
                           "confirm_production=true. Dry-run first."},
                status=403)
        upload = request.FILES.get("file")
        if upload is not None and upload.size > _MAX_MEMBER_BYTES:
            return Response({"detail": "Resolved-names CSV is too large."},
                            status=400)
        kwargs = {"dry_run": mode == "dry-run",
                  "confirm_production": confirm_production}
        program = str(request.data.get("program") or "").strip()
        if program:
            kwargs["program"] = program
        out = io.StringIO()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                if upload is not None:
                    path = Path(tmp) / "resolved-names.csv"
                    path.write_bytes(upload.read())
                    kwargs["resolved_names"] = str(path)
                call_command("cleanup_names", stdout=out, **kwargs)
        except CommandError:
            logger.warning("cleanup_names_api failed user=%s mode=%s",
                           request.user.pk, mode)
            return Response(
                {"detail": "Cleanup failed; nothing was written.",
                 "mode": mode}, status=400)
        counts = {key: int(value)
                  for key, value in _COUNT_LINE.findall(out.getvalue())}
        logger.info("cleanup_names_api user=%s mode=%s counts=%s",
                    request.user.pk, mode, counts)
        return Response({"mode": mode, "environment": environment,
                         "counts": counts})


class MergeDuplicatesView(APIView):
    """Run merge_duplicates. Counts only out.

    Multipart/form fields: ``mode`` = dry-run|run (default
    dry-run), ``program`` slug, ``confirm_production`` bool,
    optional ``skip_parties`` / ``skip_merge`` bools.
    """

    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        request=inline_serializer("MergeDuplicatesRequest", fields={
            "mode": serializers.ChoiceField(
                choices=["dry-run", "run"], required=False),
            "program": serializers.CharField(required=False),
            "confirm_production": serializers.BooleanField(required=False),
            "skip_parties": serializers.BooleanField(required=False),
            "skip_merge": serializers.BooleanField(required=False),
        }),
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT,
                   403: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response(
                {"detail": "mode must be 'dry-run' or 'run'."}, status=400)
        flags = {}
        for field in ("confirm_production", "skip_parties", "skip_merge"):
            flags[field] = _parse_bool(request.data.get(field), field)
            if flags[field] is None:
                return Response(
                    {"detail": f"{field} must be true or false."},
                    status=400)
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not flags["confirm_production"]:
            return Response(
                {"detail": "Refusing merge in production without "
                           "confirm_production=true. Dry-run first."},
                status=403)
        kwargs = {"dry_run": mode == "dry-run", **flags}
        program = str(request.data.get("program") or "").strip()
        if program:
            kwargs["program"] = program
        out = io.StringIO()
        try:
            call_command("merge_duplicates", stdout=out, **kwargs)
        except CommandError:
            logger.warning("merge_duplicates_api failed user=%s mode=%s",
                           request.user.pk, mode)
            return Response(
                {"detail": "Merge failed; nothing was written.",
                 "mode": mode}, status=400)
        counts = {key: int(value)
                  for key, value in _COUNT_LINE.findall(out.getvalue())}
        logger.info("merge_duplicates_api user=%s mode=%s counts=%s",
                    request.user.pk, mode, counts)
        return Response({"mode": mode, "environment": environment,
                         "counts": counts})


class CleanupOrphanFamiliesView(APIView):
    """POST admin/cleanup-orphan-families/ {mode: dry-run|run}.
    Removes families with no phone number. Counts only."""
    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response({"detail": "mode must be 'dry-run' or 'run'."},
                            status=400)
        confirm = _parse_bool(request.data.get("confirm_production"),
                              "confirm_production")
        if confirm is None:
            return Response(
                {"detail": "confirm_production must be true or false."},
                status=400)
        environment = getattr(settings, "APP_ENVIRONMENT", "") or "local"
        if environment == "production" and not confirm:
            return Response(
                {"detail": "Refusing cleanup in production without "
                           "confirm_production=true. Dry-run first."},
                status=403)
        out = io.StringIO()
        try:
            call_command("cleanup_orphan_families", stdout=out,
                         dry_run=mode == "dry-run",
                         confirm_production=confirm)
        except CommandError:
            return Response({"detail": "Cleanup failed; nothing written.",
                             "mode": mode}, status=400)
        counts = {key: int(value)
                  for key, value in _COUNT_LINE.findall(out.getvalue())}
        return Response({"mode": mode, "environment": environment,
                         "counts": counts})


class CleanupStagingFixturesView(APIView):
    """POST admin/cleanup-staging-fixtures/ {mode: dry-run|run}.

    Staff only, staging/local only (production and any other
    environment: 403, no confirm override). Deactivates active
    shelters with fixture names (demo/test/sim/fixture wording,
    cap + number, numbered shelters) and cancels their future
    open/offered shifts, so staging counts stop including places
    that do not exist. The five real shelters and realistic names
    are never touched; dry-run writes nothing; runs are
    idempotent. Response carries counts plus the shelter names.
    """

    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]
    parser_classes = [JSONParser, FormParser, MultiPartParser]

    @extend_schema(
        request=inline_serializer("CleanupStagingFixturesRequest", fields={
            "mode": serializers.ChoiceField(
                choices=["dry-run", "run"], required=False),
        }),
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT,
                   403: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        environment = (
            getattr(settings, "APP_ENVIRONMENT", "") or "local").lower()
        if environment not in ("staging", "local"):
            return Response(
                {"detail": "Staging fixture cleanup only runs on "
                           "staging or local."},
                status=403)
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response(
                {"detail": "mode must be 'dry-run' or 'run'."}, status=400)
        from .staging_cleanup import cleanup_staging_fixtures

        result = cleanup_staging_fixtures(dry_run=mode == "dry-run")
        logger.info(
            "cleanup_staging_fixtures_api user=%s mode=%s counts=%s",
            request.user.pk, mode, result["counts"])
        return Response({"mode": mode, "environment": environment,
                         **result})


class NotificationLogsView(APIView):
    """GET admin/notification-logs/ — staff-only send diagnostics.

    Recent WhatsApp NotificationLogs with masked phone and the
    provider error, so operators can debug delivery (e.g. Meta
    template/token errors) without shell/DB access. Body and
    payload are never returned: OTP payloads carry the code.
    Optional ?template=<name>&status=<status>&limit=<n<=50>.
    """

    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]

    def get(self, request):
        from apps.communications.models import NotificationLog
        from apps.communications.resolution import resolve_whatsapp

        qs = NotificationLog.objects.order_by("-created_at")
        template = request.query_params.get("template", "").strip()
        if template:
            qs = qs.filter(template=template)
        status_filter = request.query_params.get("status", "").strip()
        if status_filter:
            qs = qs.filter(status=status_filter)
        try:
            limit = min(50, max(1, int(
                request.query_params.get("limit", 20))))
        except (TypeError, ValueError):
            limit = 20
        config = resolve_whatsapp(None)
        rows = []
        for log in qs[:limit]:
            digits = "".join(c for c in log.phone if c.isdigit())
            rows.append({
                "created_at": log.created_at.isoformat(),
                "phone_masked": ("***" + digits[-4:]) if digits else "",
                "template": log.template,
                "status": log.status,
                "error": log.error[:500],
                "provider_message_id": log.provider_message_id,
                "reference_type": log.reference_type,
            })
        return Response({
            "provider_source": config.source,
            "provider_configured": bool(
                config.access_token and config.phone_number_id),
            "phone_number_id_set": bool(config.phone_number_id),
            "template_language": config.template_language,
            "api_version": config.api_version,
            "logs": rows,
        })


class CleanupRealOnlyView(APIView):
    """POST admin/cleanup-real-only/ {mode: dry-run|run};
    GET returns the last recorded report + current counts.

    Staff only, staging/local only. Removes dummy fixtures so
    staging holds only the five real shelters and real
    volunteers; a run writes a full backup export first.
    Counts only out (shelter names are public)."""
    permission_classes = [IsAuthenticated, IsStaffOrSuperuser]
    parser_classes = [JSONParser, FormParser, MultiPartParser]

    def _guard(self):
        environment = (
            getattr(settings, "APP_ENVIRONMENT", "") or "local").lower()
        if environment not in ("staging", "local"):
            return environment, Response(
                {"detail": "Real-only cleanup only runs on "
                           "staging or local."}, status=403)
        return environment, None

    def get(self, request):
        environment, error = self._guard()
        if error:
            return error
        from .real_only_cleanup import current_counts, last_cleanup_report

        return Response({
            "environment": environment,
            "last_report": last_cleanup_report(),
            "current": current_counts(),
        })

    def post(self, request):
        environment, error = self._guard()
        if error:
            return error
        mode = str(request.data.get("mode") or "dry-run").strip().lower()
        if mode not in ("dry-run", "run"):
            return Response(
                {"detail": "mode must be 'dry-run' or 'run'."}, status=400)
        from .real_only_cleanup import cleanup_real_only

        result = cleanup_real_only(dry_run=mode == "dry-run")
        logger.info(
            "cleanup_real_only_api user=%s mode=%s would_remove=%s",
            request.user.pk, mode, result["would_remove"])
        return Response({"environment": environment, **result})
