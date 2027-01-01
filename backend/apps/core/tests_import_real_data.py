"""import_real_data + two-level Organizer/Volunteer presentation tests.

All people here are fictional 555-01xx numbers; no real dataset is
ever committed. The command is operator-run with CSV paths, so the
tests write their CSVs to a temp dir.
"""
import io
import tempfile
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.communications.models import NotificationLog, WhatsAppOptIn
from apps.communications.optin import can_send_business_message
from apps.families.models import Family, FamilyMember
from apps.programs.models import (
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)
from apps.programs.permissions import roles_for_program
from apps.programs.services import volunteer_history
from apps.recognition.services import award_rankings
from apps.shelters.models import CoordinatorAssignment, Shelter, ShelterVolunteer
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer

from .tests import AnnalakshmiAPITestCase, make_user

ORG_PHONE = "+14255550101"
VOL_PHONE = "+14255550110"
NONAME_PHONE = "+14255550111"
SERVICE_ONLY_PHONE = "+14255550112"


class ImportRealDataTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = get_default_program()
        self.porchlight = Shelter.objects.create(
            program=self.program, name="Porchlight", meals_needed=60)
        self.helens = Shelter.objects.create(
            program=self.program, name="Helen's Place", meals_needed=40)
        self.today = timezone.localdate()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def csv(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def run_import(self, **kwargs):
        out = io.StringIO()
        call_command("import_real_data", stdout=out, **kwargs)
        return out.getvalue()

    def standard_files(self):
        d1 = (self.today - timedelta(days=7)).isoformat()
        d2 = (self.today - timedelta(days=14)).isoformat()
        volunteers = self.csv("volunteers.csv", (
            "phone,name,family_name,email,shelter,city\n"
            f"{VOL_PHONE},Fictional Volunteer,Fictional Family,"
            "vol@example.org,Porchlight,Bellevue\n"
            # Blank name + family: phone number becomes the name.
            f"{NONAME_PHONE},,,,Helen's Place,\n"
            # Duplicate phone inside the file: counted, skipped.
            f"{VOL_PHONE},Duplicate Row,,,,\n"))
        organizers = self.csv("organizers.csv", (
            "phone,name\n"
            f"{ORG_PHONE},Fictional Organizer\n"))
        services = self.csv("services.csv", (
            "date,shelter,phone,name,meals\n"
            # Meals blank: defaults to Porchlight's 60.
            f"{d1},Porchlight,{VOL_PHONE},,\n"
            f"{d2},Helen's Place,{VOL_PHONE},,35\n"
            # Duplicate service row (family+date+shelter).
            f"{d1},Porchlight,{VOL_PHONE},,99\n"
            # Not in the volunteers file: record is created for them.
            f"{d1},Porchlight,{SERVICE_ONLY_PHONE},Service Only,\n"
            # Name-only past service, no phone anywhere.
            f"{d2},Porchlight,,Name Only Family,50\n"))
        return volunteers, organizers, services

    def test_import_creates_everything_and_is_idempotent(self):
        volunteers, organizers, services = self.standard_files()
        out = self.run_import(volunteers=volunteers, organizers=organizers,
                              services=services)
        self.assertIn("volunteers_created=2", out)
        self.assertIn("volunteers_duplicate_rows=1", out)
        self.assertIn("organizers_created=1", out)
        self.assertIn("services_created=4", out)
        self.assertIn("services_duplicate=1", out)

        # Phone-only volunteer: family + member, no login, membership,
        # shelter mapping, opt-in unknown and blocked, no welcome sent.
        member = FamilyMember.objects.get(phone=VOL_PHONE)
        self.assertIsNone(member.user)
        self.assertFalse(User.objects.filter(phone=VOL_PHONE).exists())
        family = member.family
        self.assertEqual(family.name, "Fictional Family")
        self.assertIsNone(family.preferred_shelter)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.program, family=family,
            status=ProgramMembership.Status.ACTIVE).exists())
        self.assertTrue(ShelterVolunteer.objects.filter(
            shelter=self.porchlight, family=family, is_active=True).exists())
        opt_in = WhatsAppOptIn.objects.get(program=self.program, family=family)
        self.assertEqual(opt_in.status, WhatsAppOptIn.Status.UNKNOWN)
        allowed, reason, _ = can_send_business_message(
            self.program, family, phone=VOL_PHONE)
        self.assertFalse(allowed)
        self.assertEqual(reason, "opt_in_unknown")
        self.assertFalse(NotificationLog.objects.exists())

        # Phone-as-name where the name was blank.
        noname = FamilyMember.objects.get(phone=NONAME_PHONE)
        self.assertEqual(noname.name, NONAME_PHONE)
        self.assertEqual(noname.family.name, NONAME_PHONE)

        # Organizer: login user, supervisor + coordinator of ALL
        # shelters, no family/volunteer profile, labelled Organizer.
        organizer = User.objects.get(phone=ORG_PHONE)
        self.assertTrue(ProgramSupervisor.objects.filter(
            program=self.program, user=organizer, is_active=True).exists())
        self.assertEqual(
            CoordinatorAssignment.objects.filter(
                user=organizer, is_active=True).count(), 2)
        self.assertFalse(FamilyMember.objects.filter(phone=ORG_PHONE).exists())
        roles = roles_for_program(organizer, self.program)
        self.assertEqual(roles["display_role"], "organizer")
        self.assertEqual(roles["display_role_label"], "Organizer")
        self.assertTrue(roles["is_organizer"])
        self.assertTrue(roles["can_manage_setup"])
        self.assertEqual(set(roles["organizer_shelter_ids"]),
                         {str(self.porchlight.id), str(self.helens.id)})

        # Past services: shift + completed assignment + verified
        # record, meals defaulting by shelter, feeding history/awards.
        records = ServiceRecord.objects.filter(family=family)
        self.assertEqual(records.count(), 2)
        self.assertEqual(
            records.get(shelter=self.porchlight).meals_served, 60)
        self.assertEqual(records.get(shelter=self.helens).meals_served, 35)
        self.assertTrue(all(r.verified and r.shift_id for r in records))
        self.assertEqual(ShiftOffer.objects.filter(
            family=family, status=ShiftOffer.Status.COMPLETED).count(), 2)
        self.assertEqual(Shift.objects.filter(
            shelter=self.porchlight,
            status=Shift.Status.COMPLETED).count(), 2)
        history = volunteer_history(self.program, family)
        self.assertEqual(history["counts"]["service_records"], 2)
        self.assertEqual(history["counts"]["meals_served"], 95)
        self.assertEqual(history["counts"]["past"], 2)
        # Imported fixture phones are fictional, so the family is
        # flagged test (#245) and rankings need include_test here.
        ranking = {r["family_id"]: r for r in award_rankings(
            program=self.program, include_test=True)}
        self.assertEqual(ranking[str(family.id)]["services_last_12m"], 2)
        self.assertEqual(ranking[str(family.id)]["meals_served"], 95)
        # Service-only and name-only people got records too.
        self.assertTrue(FamilyMember.objects.filter(
            phone=SERVICE_ONLY_PHONE).exists())
        self.assertTrue(Family.objects.filter(
            name="Name Only Family").exists())

        counts_before = (Family.objects.count(), User.objects.count(),
                         ServiceRecord.objects.count(),
                         Shift.objects.count(), ShiftOffer.objects.count(),
                         ProgramMembership.objects.count(),
                         WhatsAppOptIn.objects.count())
        out = self.run_import(volunteers=volunteers, organizers=organizers,
                              services=services)
        self.assertIn("volunteers_created=0", out)
        self.assertIn("volunteers_existing=2", out)
        self.assertIn("organizers_created=0", out)
        self.assertIn("organizers_existing=1", out)
        self.assertIn("organizer_supervisor_grants=0", out)
        self.assertIn("organizer_coordinator_grants=0", out)
        self.assertIn("services_created=0", out)
        self.assertIn("services_duplicate=5", out)
        self.assertEqual(counts_before, (
            Family.objects.count(), User.objects.count(),
            ServiceRecord.objects.count(), Shift.objects.count(),
            ShiftOffer.objects.count(), ProgramMembership.objects.count(),
            WhatsAppOptIn.objects.count()))

    def test_dry_run_reports_counts_and_writes_nothing(self):
        volunteers, organizers, services = self.standard_files()
        out = self.run_import(volunteers=volunteers, organizers=organizers,
                              services=services, dry_run=True)
        self.assertIn("DRY RUN", out)
        self.assertIn("volunteers_created=2", out)
        self.assertIn("services_created=4", out)
        self.assertFalse(Family.objects.exists())
        self.assertFalse(User.objects.exists())
        self.assertFalse(ServiceRecord.objects.exists())

    def test_row_error_rolls_back_whole_run(self):
        volunteers = self.csv("volunteers.csv",
                              f"phone,name\n{VOL_PHONE},Fictional\n")
        services = self.csv(
            "services.csv",
            f"date,shelter,phone\n{self.today.isoformat()},"
            f"No Such Shelter,{VOL_PHONE}\n")
        with self.assertRaises(CommandError):
            self.run_import(volunteers=volunteers, services=services)
        self.assertFalse(Family.objects.exists())

    def test_replace_demo_only_with_flag(self):
        call_command("seed_demo", stdout=io.StringIO())
        self.assertTrue(Family.objects.filter(is_demo=True).exists())
        self.assertTrue(User.objects.filter(phone="+15550100001").exists())
        volunteers, organizers, services = self.standard_files()

        # Without the flag demo data is untouched.
        self.run_import(volunteers=volunteers)
        self.assertTrue(Family.objects.filter(is_demo=True).exists())
        self.assertTrue(User.objects.filter(phone="+15550100002").exists())

        # A staff login on a demo-range number is never deleted.
        make_user("+14255550199", "Fictional Staff", staff=True)
        out = self.run_import(volunteers=volunteers, organizers=organizers,
                              services=services, replace_demo=True)
        # 18 seed families + 2 seed organizer families, now flagged
        # test at creation because their phones are fictional (#245).
        self.assertIn("demo_families_removed=20", out)
        # The imported fictional volunteer survives (below) and is
        # flagged test; no seed demo family remains.
        self.assertFalse(Family.objects.filter(
            is_demo=True).exclude(
            members__phone__in=[VOL_PHONE, ORG_PHONE, NONAME_PHONE,
                                SERVICE_ONLY_PHONE]).exists())
        self.assertFalse(Family.objects.filter(
            name__regex=r"^Demo Family \d+$").exists())
        self.assertFalse(User.objects.filter(
            phone__in=["+15550100001", "+15550100002"]).exists())
        self.assertTrue(User.objects.filter(phone="+14255550199").exists())
        # Shelters are kept; the imported (fictional) people survive
        # because replacement happens before the import.
        self.assertTrue(Shelter.objects.filter(name="Porchlight").exists())
        self.assertTrue(FamilyMember.objects.filter(phone=VOL_PHONE).exists())
        self.assertTrue(User.objects.filter(phone=ORG_PHONE).exists())
        self.assertFalse(ServiceRecord.objects.filter(
            family__name__startswith="Demo").exists())

    @override_settings(APP_ENVIRONMENT="production")
    def test_production_refused_without_confirmation(self):
        volunteers, _, _ = self.standard_files()
        with self.assertRaises(CommandError):
            self.run_import(volunteers=volunteers)
        with self.assertRaises(CommandError):
            self.run_import(volunteers=volunteers, dry_run=True)
        self.assertFalse(Family.objects.exists())
        # Confirmed dry-run reports, confirmed run imports.
        out = self.run_import(volunteers=volunteers, dry_run=True,
                              confirm_production=True)
        self.assertIn("environment=production", out)
        self.assertFalse(Family.objects.exists())
        self.run_import(volunteers=volunteers, confirm_production=True)
        self.assertTrue(FamilyMember.objects.filter(phone=VOL_PHONE).exists())

    def test_import_never_overrides_opt_out_or_removed_membership(self):
        family = Family.objects.create(name="Opted Out Family")
        FamilyMember.objects.create(
            family=family, name="Opted Out", phone=VOL_PHONE,
            is_primary=True)
        ProgramMembership.objects.create(
            program=self.program, family=family,
            status=ProgramMembership.Status.REMOVED, joined_via="app")
        WhatsAppOptIn.objects.create(
            program=self.program, family=family,
            status=WhatsAppOptIn.Status.OPTED_OUT, source="inbound_stop")
        volunteers = self.csv("volunteers.csv",
                              f"phone,name\n{VOL_PHONE},Opted Out\n")
        out = self.run_import(volunteers=volunteers)
        self.assertIn("memberships_kept_removed=1", out)
        self.assertEqual(ProgramMembership.objects.get(
            program=self.program, family=family).status,
            ProgramMembership.Status.REMOVED)
        self.assertEqual(WhatsAppOptIn.objects.get(
            program=self.program, family=family).status,
            WhatsAppOptIn.Status.OPTED_OUT)

    def test_two_level_presentation_in_api(self):
        # Coordinator-only: Organizer, own shelter scope, no setup.
        coordinator = make_user("+14255550120", "Fictional Coordinator")
        CoordinatorAssignment.objects.create(user=coordinator,
                                             shelter=self.porchlight)
        # Supervisor-only: Organizer, all shelters, setup access.
        supervisor = make_user("+14255550121", "Fictional Supervisor")
        ProgramSupervisor.objects.create(program=self.program,
                                         user=supervisor)
        # Volunteer-only: Volunteer.
        volunteers, _, _ = self.standard_files()
        self.run_import(volunteers=volunteers)
        volunteer_user = make_user(VOL_PHONE, "Fictional Volunteer")
        member = FamilyMember.objects.get(phone=VOL_PHONE)
        member.user = volunteer_user
        member.save(update_fields=["user", "updated_at"])

        def me(user):
            token, _ = Token.objects.get_or_create(user=user)
            self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
            response = self.client.get("/api/v1/auth/me/")
            self.assertEqual(response.status_code, 200)
            return response.data

        data = me(coordinator)
        self.assertTrue(data["is_organizer"])
        entry = data["program_roles"][0]
        self.assertEqual(entry["display_role_label"], "Organizer")
        self.assertFalse(entry["can_manage_setup"])
        self.assertEqual(entry["organizer_shelter_ids"],
                         [str(self.porchlight.id)])
        program_row = data["programs"][0]
        self.assertEqual(program_row["display_role"], "organizer")
        self.assertEqual(program_row["display_role_label"], "Organizer")

        entry = me(supervisor)["program_roles"][0]
        self.assertEqual(entry["display_role_label"], "Organizer")
        self.assertTrue(entry["can_manage_setup"])
        self.assertEqual(set(entry["organizer_shelter_ids"]),
                         {str(self.porchlight.id), str(self.helens.id)})

        data = me(volunteer_user)
        self.assertFalse(data["is_organizer"])
        entry = data["program_roles"][0]
        self.assertEqual(entry["display_role"], "volunteer")
        self.assertEqual(entry["display_role_label"], "Volunteer")
        self.assertFalse(entry["can_manage_setup"])

    @override_settings(DEBUG=False, APP_ENVIRONMENT="staging",
                       WHATSAPP_PROVIDER="console")
    def test_imported_organizer_claims_record_on_first_login(self):
        """Imported people are volunteers/organizers with history, just
        not users yet. First login (staging prefilled code) claims the
        record: organizer roles attach to the claimed user, history /
        awards are visible immediately, and a skippable profile-setup
        prompt is flagged until name/consents are confirmed."""
        d1 = (self.today - timedelta(days=7)).isoformat()
        volunteers = self.csv("volunteers.csv", (
            "phone,name,family_name,shelter\n"
            f"{ORG_PHONE},Fictional Organizer,Organizer Family,Porchlight\n"
            f"{VOL_PHONE},Fictional Volunteer,Fictional Family,Porchlight\n"))
        organizers = self.csv("organizers.csv", (
            f"phone,name\n{ORG_PHONE},Fictional Organizer\n"))
        services = self.csv("services.csv", (
            "date,shelter,phone,meals\n"
            f"{d1},Porchlight,{ORG_PHONE},60\n"
            f"{d1},Porchlight,{VOL_PHONE},60\n"))
        self.run_import(volunteers=volunteers, organizers=organizers,
                        services=services)
        # Not a user yet: volunteer record unclaimed.
        self.assertIsNone(FamilyMember.objects.get(phone=VOL_PHONE).user)

        def staging_login(phone):
            resp = self.client.post("/api/v1/auth/otp/request/",
                                    {"phone": phone}, format="json")
            self.assertIn("staging_demo_code", resp.data)
            resp = self.client.post(
                "/api/v1/auth/otp/verify/",
                {"phone": phone, "code": resp.data["staging_demo_code"]},
                format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
            self.client.credentials(
                HTTP_AUTHORIZATION=f"Token {resp.data['token']}")
            return resp.data

        # Organizer: roles were pre-granted to the login user, the
        # volunteer record claims onto that same user.
        data = staging_login(ORG_PHONE)
        self.assertTrue(data["claimed_volunteer_record"])
        self.assertTrue(data["user"]["is_organizer"])
        # Privacy opt-outs default OFF: no setup prompt for consents.
        self.assertNotIn("consents",
                         data["user"]["profile_setup_reasons"])
        organizer = User.objects.get(phone=ORG_PHONE)
        self.assertEqual(
            FamilyMember.objects.get(phone=ORG_PHONE).user, organizer)
        self.assertTrue(ProgramSupervisor.objects.filter(
            program=self.program, user=organizer, is_active=True).exists())
        self.assertEqual(CoordinatorAssignment.objects.filter(
            user=organizer, is_active=True).count(), 2)
        history = self.client.get("/api/v1/me/history/").data
        self.assertEqual(history["totals"]["service_records"], 1)
        summary = self.client.get(
            f"/api/v1/programs/{self.program.slug}/home-summary/").data
        self.assertIsNotNone(summary["supervisor"])
        self.assertEqual(
            summary["volunteer"]["history"]["total_services"], 1)
        self.assertTrue(summary["volunteer"]["history"]["award_tier"])

        # Plain volunteer: same claim + history; opt-outs default
        # OFF so no consent setup prompt.
        data = staging_login(VOL_PHONE)
        self.assertTrue(data["claimed_volunteer_record"])
        self.assertFalse(data["user"]["is_organizer"])
        self.assertNotIn("consents",
                         data["user"]["profile_setup_reasons"])
        member = FamilyMember.objects.get(phone=VOL_PHONE)
        resp = self.client.post(
            f"/api/v1/families/me/members/{member.id}/consents/",
            {"hide_phone": False, "no_tagging": False,
             "photo": True, "birthday": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        me = self.client.get("/api/v1/auth/me/").data
        self.assertFalse(me["profile_setup_needed"], me)


class ImportRealDataEnvTests(AnnalakshmiAPITestCase):
    """Env-triggered import (Railway staging, no shell). Fictional data."""

    def _b64_zip(self, files):
        import base64
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, text)
        return base64.b64encode(buf.getvalue()).decode()

    def test_env_dry_run_writes_nothing_then_run_imports(self):
        import os
        from unittest import mock
        b64 = self._b64_zip({
            "organizers.csv": f"name,phone\nEnv Organizer,{ORG_PHONE}\n",
            "volunteers.csv": f"name,phone\nEnv Volunteer,{VOL_PHONE}\n",
        })
        env = {"IMPORT_REAL_DATA_B64": b64,
               "IMPORT_REAL_DATA_MODE": "dry-run"}
        with mock.patch.dict(os.environ, env):
            call_command("import_real_data_env", stdout=io.StringIO())
        self.assertFalse(User.objects.filter(phone=ORG_PHONE).exists())
        env["IMPORT_REAL_DATA_MODE"] = "run"
        with mock.patch.dict(os.environ, env):
            call_command("import_real_data_env", stdout=io.StringIO())
        self.assertTrue(User.objects.filter(phone=ORG_PHONE).exists())
        self.assertTrue(FamilyMember.objects.filter(phone=VOL_PHONE).exists())

    def test_env_refuses_production_and_bad_zip(self):
        import os
        from unittest import mock
        with override_settings(APP_ENVIRONMENT="production"):
            with mock.patch.dict(os.environ,
                                 {"IMPORT_REAL_DATA_B64": "eA=="}):
                with self.assertRaises(CommandError):
                    call_command("import_real_data_env",
                                 stdout=io.StringIO())
        with mock.patch.dict(os.environ,
                             {"IMPORT_REAL_DATA_B64": "not-base64!!"}):
            with self.assertRaises(CommandError):
                call_command("import_real_data_env", stdout=io.StringIO())


class ImportRealDataApiTests(AnnalakshmiAPITestCase):
    """Staff-only zip-upload endpoint. Fictional 555 data only."""

    URL = "/api/v1/admin/import-real-data/"

    def setUp(self):
        self.program = get_default_program()
        Shelter.objects.create(program=self.program, name="Porchlight",
                               meals_needed=60)
        self.today = timezone.localdate()

    def zip_upload(self, files=None):
        import zipfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        if files is None:
            d1 = (self.today - timedelta(days=7)).isoformat()
            files = {
                "organizers.csv": f"phone,name\n{ORG_PHONE},Api Organizer\n",
                "volunteers.csv": f"phone,name\n{VOL_PHONE},Api Volunteer\n",
                "services.csv": (f"date,shelter,phone,meals\n"
                                 f"{d1},Porchlight,{VOL_PHONE},55\n"),
            }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, text)
        return SimpleUploadedFile("import.zip", buf.getvalue(),
                                  content_type="application/zip")

    def auth(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def test_non_staff_forbidden_and_anonymous_unauthorized(self):
        self.client.credentials()
        resp = self.client.post(self.URL, {"file": self.zip_upload()},
                                format="multipart")
        self.assertEqual(resp.status_code, 401)
        self.auth(make_user("+14255550130", "Plain Volunteer"))
        resp = self.client.post(self.URL, {"file": self.zip_upload()},
                                format="multipart")
        self.assertEqual(resp.status_code, 403)
        # An organizer (supervisor) is not staff: still forbidden.
        organizer = make_user("+14255550131", "Organizer Only")
        ProgramSupervisor.objects.create(program=self.program,
                                         user=organizer)
        self.auth(organizer)
        resp = self.client.post(self.URL, {"file": self.zip_upload()},
                                format="multipart")
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Family.objects.exists())

    def test_staff_dry_run_rolls_back_then_run_imports(self):
        self.auth(make_user("+14255550132", "Staff", staff=True))
        resp = self.client.post(
            self.URL, {"file": self.zip_upload(), "mode": "dry-run"},
            format="multipart")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["mode"], "dry-run")
        self.assertEqual(resp.data["counts"]["volunteers_created"], 1)
        self.assertEqual(resp.data["counts"]["organizers_created"], 1)
        self.assertEqual(resp.data["counts"]["services_created"], 1)
        self.assertFalse(Family.objects.exists())
        self.assertFalse(User.objects.filter(phone=ORG_PHONE).exists())

        resp = self.client.post(
            self.URL,
            {"file": self.zip_upload(), "mode": "run",
             "replace_demo": "true"},
            format="multipart")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["replace_demo"])
        self.assertEqual(resp.data["counts"]["errors"], 0)
        # Counts only: no phone numbers anywhere in the response.
        self.assertNotIn(VOL_PHONE, str(resp.data))
        self.assertNotIn(ORG_PHONE, str(resp.data))
        self.assertTrue(FamilyMember.objects.filter(phone=VOL_PHONE).exists())
        self.assertTrue(User.objects.filter(phone=ORG_PHONE).exists())
        self.assertEqual(ServiceRecord.objects.count(), 1)

    def test_superuser_without_staff_flag_allowed(self):
        admin = make_user("+14255550133", "Superuser")
        admin.is_superuser = True
        admin.save(update_fields=["is_superuser"])
        self.auth(admin)
        resp = self.client.post(self.URL, {"file": self.zip_upload()},
                                format="multipart")
        self.assertEqual(resp.status_code, 200, resp.data)

    @override_settings(APP_ENVIRONMENT="production")
    def test_production_refused_without_confirmation(self):
        self.auth(make_user("+14255550134", "Staff", staff=True))
        resp = self.client.post(
            self.URL, {"file": self.zip_upload(), "mode": "run"},
            format="multipart")
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Family.objects.exists())
        resp = self.client.post(
            self.URL,
            {"file": self.zip_upload(), "mode": "dry-run",
             "confirm_production": "true"},
            format="multipart")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(Family.objects.exists())

    def test_bad_zip_and_bad_mode_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.auth(make_user("+14255550135", "Staff", staff=True))
        resp = self.client.post(
            self.URL,
            {"file": SimpleUploadedFile("x.zip", b"not a zip")},
            format="multipart")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(
            self.URL, {"file": self.zip_upload(), "mode": "yolo"},
            format="multipart")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post(self.URL, {"mode": "run"},
                                format="multipart")
        self.assertEqual(resp.status_code, 400)
