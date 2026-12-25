"""Env-triggered real-data import for platforms without shell access.

Railway staging has no operator shell, so the CSVs travel as one
base64 zip in an environment variable, set privately in the
dashboard, never committed:

  IMPORT_REAL_DATA_B64   base64 zip containing volunteers.csv,
                         organizers.csv, services.csv (any subset)
  IMPORT_REAL_DATA_MODE  "dry-run" (default) or "run"
  IMPORT_REPLACE_DEMO    "true" to pass --replace-demo

Entrypoint runs this after migrations when IMPORT_REAL_DATA_B64 is
set. Dry-run first, read counts in deploy logs, then set mode=run
and redeploy, then unset all three variables and redeploy again.
Idempotent (import_real_data dedupes), so a repeated run is a no-op.

Staging/local only: refuses APP_ENVIRONMENT=production. Production
imports run import_real_data directly with --confirm-production.
Counts only are logged; CSV contents/phones are never printed.
"""
import base64
import binascii
import io
import os
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

_FILES = ("volunteers", "organizers", "services")


class Command(BaseCommand):
    help = "Import real data from IMPORT_REAL_DATA_B64 zip (staging only)."

    def handle(self, *args, **options):
        if getattr(settings, "APP_ENVIRONMENT", "") in ("beta", "production"):
            raise CommandError(
                "import_real_data_env refuses to run in production; "
                "run import_real_data with --confirm-production.")
        raw = os.environ.get("IMPORT_REAL_DATA_B64", "").strip()
        if not raw:
            raise CommandError("IMPORT_REAL_DATA_B64 is not set.")
        mode = os.environ.get("IMPORT_REAL_DATA_MODE", "dry-run").strip()
        if mode not in ("dry-run", "run"):
            raise CommandError(
                "IMPORT_REAL_DATA_MODE must be 'dry-run' or 'run'.")
        try:
            blob = base64.b64decode(raw, validate=True)
            archive = zipfile.ZipFile(io.BytesIO(blob))
        except (binascii.Error, zipfile.BadZipFile) as exc:
            raise CommandError(
                "IMPORT_REAL_DATA_B64 is not a base64 zip.") from exc
        names = {Path(n).name for n in archive.namelist()}
        present = [f for f in _FILES if f"{f}.csv" in names]
        if not present:
            raise CommandError(
                "Zip contains none of volunteers.csv / organizers.csv "
                "/ services.csv.")
        with tempfile.TemporaryDirectory() as tmp:
            kwargs = {}
            for name in present:
                member = next(n for n in archive.namelist()
                              if Path(n).name == f"{name}.csv")
                path = Path(tmp) / f"{name}.csv"
                path.write_bytes(archive.read(member))
                kwargs[name] = str(path)
            if os.environ.get("IMPORT_REPLACE_DEMO", "") == "true":
                kwargs["replace_demo"] = True
            if mode == "dry-run":
                kwargs["dry_run"] = True
            self.stdout.write(
                f"import_real_data_env mode={mode} files={present} "
                f"replace_demo={bool(kwargs.get('replace_demo'))}")
            call_command("import_real_data", **kwargs)
        self.stdout.write(self.style.WARNING(
            "Unset IMPORT_REAL_DATA_B64 / IMPORT_REAL_DATA_MODE / "
            "IMPORT_REPLACE_DEMO and redeploy."))
