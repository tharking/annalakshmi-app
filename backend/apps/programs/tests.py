"""Multi-program tests: isolation, supervisor channel config with
encrypted write-only secrets, signup-link join, provider resolution,
and the seeded Sewa Annalakshmi program structure."""
import io
import json
from unittest.mock import patch

from django.core.management import call_command
from django.test import override_settings
from rest_framework.authtoken.models import Token

from apps.accounts.models import User
from apps.communications.providers import send_whatsapp
from apps.communications.resolution import resolve_social, resolve_whatsapp
from apps.core.tests import AnnalakshmiAPITestCase, make_family, make_user
from apps.recognition.models import RecognitionPost
from apps.recognition.services import publish_recognition_post
from apps.shelters.models import Shelter, ShelterVolunteer

from .models import (
    ChannelConfigAuditLog,
    Program,
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
    get_default_program,
)


def auth(client, user):
    token, _ = Token.objects.get_or_create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class ProgramIsolationTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.default = get_default_program()
        self.other = Program.objects.create(
            name="Annalakshmi Austin", slug="annalakshmi-austin",
            city="Austin", region="Texas")
        self.shelter_a = Shelter.objects.create(
            program=self.default, name="Porchlight", city="Seattle")
        self.shelter_b = Shelter.objects.create(
            program=self.other, name="Porchlight", city="Austin")
        self.supervisor_b = make_user("+14255550600", "Austin Supervisor")
        ProgramSupervisor.objects.create(program=self.other,
                                         user=self.supervisor_b)
        self.volunteer_a = make_user("+14255550601", "Seattle Volunteer")
        self.family_a, _ = make_family(
            "Seattle Family", phone="+14255550601", user=self.volunteer_a)
        ProgramMembership.objects.create(program=self.default,
                                         family=self.family_a)

    def test_same_shelter_name_allowed_in_different_programs(self):
        self.assertEqual(self.shelter_a.slug, self.shelter_b.slug)
        self.assertNotEqual(self.shelter_a.program_id, self.shelter_b.program_id)

    def test_volunteer_sees_only_own_program_shelters(self):
        auth(self.client, self.volunteer_a)
        resp = self.client.get("/api/v1/shelters/")
        self.assertEqual([s["id"] for s in resp.data], [str(self.shelter_a.id)])
        resp = self.client.get(f"/api/v1/shelters/{self.shelter_b.id}/")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get(f"/api/v1/programs/{self.other.slug}/")
        self.assertEqual(resp.status_code, 404)

    def test_supervisor_manages_own_program_only(self):
        auth(self.client, self.supervisor_b)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "Austin Shelter", "program_slug": self.other.slug,
            "address": "1 Main St, Austin"},
            format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["program_slug"], self.other.slug)
        # Cannot add shelters to, or read channel config of, Seattle.
        resp = self.client.post("/api/v1/shelters/", {
            "name": "Sneaky", "program_slug": self.default.slug}, format="json")
        self.assertEqual(resp.status_code, 403)
        resp = self.client.get(
            f"/api/v1/programs/{self.default.slug}/channel-config/")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get(f"/api/v1/programs/{self.other.slug}/members/")
        self.assertEqual(resp.status_code, 200)

    def test_supervisor_adds_and_removes_volunteer_by_phone(self):
        auth(self.client, self.supervisor_b)
        resp = self.client.post(f"/api/v1/programs/{self.other.slug}/members/",
                                {"phone": "+14255550601"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.other, family=self.family_a,
            status="active").exists())
        resp = self.client.delete(
            f"/api/v1/programs/{self.other.slug}/members/{self.family_a.id}/")
        self.assertEqual(resp.status_code, 204)
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.other, family=self.family_a,
            status="removed").exists())

    def test_only_admin_creates_programs_and_supervisors(self):
        auth(self.client, self.supervisor_b)
        resp = self.client.post("/api/v1/programs/",
                                {"name": "New City"}, format="json")
        self.assertEqual(resp.status_code, 403)
        resp = self.client.post(
            f"/api/v1/programs/{self.other.slug}/supervisors/",
            {"phone": "+14255550609"}, format="json")
        self.assertEqual(resp.status_code, 410)
        admin = make_user("+14255550602", "Admin", staff=True)
        auth(self.client, admin)
        resp = self.client.post("/api/v1/programs/", {
            "name": "Annalakshmi Denver", "city": "Denver"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["slug"], "annalakshmi-denver")
        resp = self.client.post(
            "/api/v1/programs/annalakshmi-denver/access-settings/",
            {"action": "add_organizer", "phone": "+14255550609",
             "name": "Denver Supervisor"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(
            [o["phone"] for o in resp.data["organizers"]],
            ["+14255550609"])


class ChannelConfigTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Annalakshmi Austin", slug="annalakshmi-austin")
        self.supervisor = make_user("+14255550610", "Supervisor")
        ProgramSupervisor.objects.create(program=self.program,
                                         user=self.supervisor)
        auth(self.client, self.supervisor)
        self.url = f"/api/v1/programs/{self.program.slug}/channel-config/"

    def test_secret_write_only_masked_and_encrypted(self):
        resp = self.client.patch(self.url, {
            "whatsapp_enabled": True,
            "whatsapp_phone_number_id": "1234567890",
            "whatsapp_display_number": "+1 512 555 0100",
            "whatsapp_access_token": "EAAB-secret-token-wxyz",
            "facebook_enabled": True,
            "facebook_page_id": "page42",
            "facebook_handle": "@annalakshmi.austin",
            "facebook_page_access_token": "fb-secret-abcd",
            "posting_mode": "dry_run",
        }, format="json")
        self.assertEqual(resp.status_code, 200)
        blob = str(resp.data)
        self.assertNotIn("EAAB-secret-token-wxyz", blob)
        self.assertNotIn("fb-secret-abcd", blob)
        self.assertTrue(resp.data["whatsapp_access_token_configured"])
        self.assertTrue(resp.data["whatsapp_access_token_masked"]
                        .endswith("wxyz"))
        config = ProgramChannelConfig.objects.get(program=self.program)
        self.assertNotIn("EAAB-secret", config.whatsapp_access_token_enc)
        self.assertEqual(config.get_secret("whatsapp_access_token"),
                         "EAAB-secret-token-wxyz")
        # Audit log records field names, never values, and who changed it.
        audit = ChannelConfigAuditLog.objects.get(program=self.program)
        self.assertEqual(audit.changed_by, self.supervisor)
        self.assertIn("whatsapp_access_token", audit.changed_fields)
        self.assertNotIn("EAAB", str(audit.changed_fields))
        # GET also never reveals secrets.
        resp = self.client.get(self.url)
        self.assertNotIn("EAAB-secret", str(resp.data))
        # Omitting a secret leaves it; empty string clears it.
        self.client.patch(self.url, {"whatsapp_display_number": "+1 512 555 0101"},
                          format="json")
        config.refresh_from_db()
        self.assertEqual(config.get_secret("whatsapp_access_token"),
                         "EAAB-secret-token-wxyz")
        self.client.patch(self.url, {"whatsapp_access_token": ""}, format="json")
        config.refresh_from_db()
        self.assertEqual(config.get_secret("whatsapp_access_token"), "")
        self.assertFalse(config.secret_configured("whatsapp_access_token"))

    def test_volunteer_cannot_read_channel_config(self):
        volunteer = make_user("+14255550611", "Volunteer")
        fam, _ = make_family("Austin Family", phone="+14255550611",
                             user=volunteer)
        ProgramMembership.objects.create(program=self.program, family=fam)
        auth(self.client, volunteer)
        self.assertEqual(self.client.get(self.url).status_code, 404)


class SignupLinkTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.default = get_default_program()
        self.other = Program.objects.create(
            name="Annalakshmi Austin", slug="annalakshmi-austin",
            brand_name="Annalakshmi Austin", tagline="Serve Austin")
        self.shelter_b = Shelter.objects.create(
            program=self.other, name="Austin Shelter", city="Austin")
        Shelter.objects.create(program=self.default, name="Porchlight")

    def test_public_signup_info_scoped_to_program(self):
        resp = self.client.get(f"/api/v1/programs/{self.other.slug}/signup/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["brand_name"], "Annalakshmi Austin")
        self.assertEqual([s["name"] for s in resp.data["shelters"]],
                         ["Austin Shelter"])
        self.assertIn(f"/signup/{self.other.slug}", resp.data["signup_url"])

    def test_public_signup_unknown_program_is_clean_404(self):
        # Unseeded staging: no such program -> 404, never 500.
        resp = self.client.get("/api/v1/programs/no-such-program/signup/")
        self.assertEqual(resp.status_code, 404)

    def test_public_signup_inactive_program_is_clean_404(self):
        self.other.is_active = False
        self.other.save(update_fields=["is_active"])
        resp = self.client.get(f"/api/v1/programs/{self.other.slug}/signup/")
        self.assertEqual(resp.status_code, 404)

    def test_legacy_signup_unknown_shelter_is_clean_404(self):
        resp = self.client.get(
            "/api/v1/programs/signup-by-shelter/no-such-shelter/")
        self.assertEqual(resp.status_code, 404)

    def test_legacy_shelter_only_link_resolves_to_default_program(self):
        resp = self.client.get("/api/v1/programs/signup-by-shelter/porchlight/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["slug"], self.default.slug)
        self.assertEqual(resp.data["selected_shelter_slug"], "porchlight")

    def test_join_via_signup_link_creates_membership(self):
        user = make_user("+14255550620", "Joiner")
        auth(self.client, user)
        resp = self.client.post("/api/v1/families/", {
            "name": "Joiner Family", "program_slug": self.other.slug,
            "preferred_shelter": str(self.shelter_b.id)}, format="json")
        self.assertEqual(resp.status_code, 201)
        family = user.family_member.family
        self.assertTrue(ProgramMembership.objects.filter(
            program=self.other, family=family, status="active").exists())
        # Signup preferred_shelter/shelter_slug create no mapping
        # and set no preferred/main shelter.
        self.assertIsNone(family.preferred_shelter)
        self.assertFalse(ShelterVolunteer.objects.filter(
            family=family).exists())
        # Explicit join endpoint is idempotent.
        resp = self.client.post(f"/api/v1/programs/{self.other.slug}/join/",
                                {"shelter_slug": self.shelter_b.slug},
                                format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(ProgramMembership.objects.filter(
            program=self.other, family=family).count(), 1)
        self.assertFalse(ShelterVolunteer.objects.filter(
            family=family).exists())


class ProviderResolutionTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.program = Program.objects.create(
            name="Annalakshmi Austin", slug="annalakshmi-austin")
        self.config = ProgramChannelConfig.objects.create(
            program=self.program, whatsapp_enabled=True,
            whatsapp_phone_number_id="999888",
            whatsapp_otp_template="austin_otp",
            facebook_enabled=True, facebook_page_id="austinpage",
            posting_mode="live")
        self.config.set_secret("whatsapp_access_token", "program-token")
        self.config.set_secret("facebook_page_access_token", "program-fb-token")
        self.config.save()

    @override_settings(WHATSAPP_PROVIDER="cloud",
                       WHATSAPP_ACCESS_TOKEN="env-token",
                       WHATSAPP_PHONE_NUMBER_ID="111222")
    def test_program_whatsapp_wins_over_env(self):
        resolved = resolve_whatsapp(self.program)
        self.assertEqual(resolved.source, "program")
        self.assertEqual(resolved.phone_number_id, "999888")
        self.assertEqual(resolved.access_token, "program-token")
        # No program context: env account.
        self.assertEqual(resolve_whatsapp(None).source, "env")

    def test_send_uses_program_account_and_template(self):
        fake = io.BytesIO(json.dumps(
            {"messages": [{"id": "wamid.1"}]}).encode())
        fake.__enter__ = lambda s: s
        fake.__exit__ = lambda s, *a: False
        with patch("apps.communications.providers.urllib.request.urlopen",
                   return_value=fake) as mock_open:
            log = send_whatsapp("+15125550200", body="code 123456",
                                payload={"code": "123456"},
                                program=self.program, template_kind="otp")
        self.assertEqual(log.status, "sent")
        self.assertEqual(log.program, self.program)
        self.assertEqual(log.template, "austin_otp")
        request = mock_open.call_args[0][0]
        self.assertIn("/999888/messages", request.full_url)
        self.assertEqual(request.headers["Authorization"],
                         "Bearer program-token")

    def test_program_social_live_and_dry_run(self):
        resolved = resolve_social("facebook", self.program)
        self.assertEqual((resolved.source, resolved.account_id, resolved.live),
                         ("program", "austinpage", True))
        post = RecognitionPost.objects.create(
            title="Thanks", body="Grateful!", program=self.program,
            status=RecognitionPost.Status.APPROVED,
            signup_url=self.program.signup_url())
        fake = io.BytesIO(json.dumps({"id": "austinpage_1"}).encode())
        fake.__enter__ = lambda s: s
        fake.__exit__ = lambda s, *a: False
        with patch("apps.communications.social.urllib.request.urlopen",
                   return_value=fake) as mock_open:
            results = publish_recognition_post(post, channels=("facebook",))
        self.assertEqual(results[0].status, "posted")
        self.assertIn("austinpage/feed", mock_open.call_args[0][0].full_url)
        # Dry-run per program never posts, even with credentials set.
        self.config.posting_mode = "dry_run"
        self.config.save(update_fields=["posting_mode"])
        post2 = RecognitionPost.objects.create(
            title="Thanks 2", body="Grateful!", program=self.program,
            status=RecognitionPost.Status.APPROVED)
        with patch("apps.communications.social.urllib.request.urlopen") as mock_open:
            results = publish_recognition_post(post2, channels=("facebook",))
        mock_open.assert_not_called()
        self.assertEqual(results[0].status, "dry_run")


class SeedProgramTests(AnnalakshmiAPITestCase):
    def test_seed_creates_program_shelters_members_supervisor(self):
        call_command("seed_demo", verbosity=0)
        call_command("seed_demo", verbosity=0)  # idempotent
        program = Program.objects.get(slug="sewa-annalakshmi")
        self.assertTrue(program.is_default)
        self.assertEqual(program.shelters.count(), 5)
        self.assertEqual(program.memberships.filter(status="active").count(), 18)
        supervisor = User.objects.get(phone="+15550100002")
        self.assertTrue(ProgramSupervisor.objects.filter(
            program=program, user=supervisor, is_active=True).exists())
        self.assertTrue(ProgramChannelConfig.objects.filter(
            program=program).exists())


class SameCityProgramsTests(AnnalakshmiAPITestCase):
    """One city, multiple programs (Kamal, Dec 20 2026): the Program,
    not the city, is the isolation boundary. Different supervisors and
    volunteer groups in the same city stay fully isolated, and even
    the same physical shelter may appear under both programs as
    separate records."""

    def setUp(self):
        self.prog_a = Program.objects.create(
            name="Annalakshmi Seattle North", slug="annalakshmi-seattle-north",
            city="Seattle", region="Puget Sound")
        self.prog_b = Program.objects.create(
            name="Annalakshmi Seattle South", slug="annalakshmi-seattle-south",
            city="Seattle", region="Puget Sound")
        # Same shelter name AND same street address under both programs.
        self.shelter_a = Shelter.objects.create(
            program=self.prog_a, name="Porchlight", city="Seattle",
            address="100 Main St, Seattle, WA")
        self.shelter_b = Shelter.objects.create(
            program=self.prog_b, name="Porchlight", city="Seattle",
            address="100 Main St, Seattle, WA")
        self.sup_a = make_user("+14255550620", "North Supervisor")
        ProgramSupervisor.objects.create(program=self.prog_a, user=self.sup_a)
        self.sup_b = make_user("+14255550621", "South Supervisor")
        ProgramSupervisor.objects.create(program=self.prog_b, user=self.sup_b)
        self.vol_a = make_user("+14255550622", "North Volunteer")
        self.family_a, _ = make_family(
            "North Family", phone="+14255550622", user=self.vol_a)
        ProgramMembership.objects.create(program=self.prog_a,
                                         family=self.family_a)
        self.vol_b = make_user("+14255550623", "South Volunteer")
        self.family_b, _ = make_family(
            "South Family", phone="+14255550623", user=self.vol_b)
        ProgramMembership.objects.create(program=self.prog_b,
                                         family=self.family_b)

    def test_same_city_same_shelter_allowed_under_both_programs(self):
        self.assertEqual(self.prog_a.city, self.prog_b.city)
        self.assertEqual(self.shelter_a.name, self.shelter_b.name)
        self.assertEqual(self.shelter_a.address, self.shelter_b.address)
        self.assertEqual(self.shelter_a.slug, self.shelter_b.slug)
        self.assertNotEqual(self.shelter_a.id, self.shelter_b.id)

    def test_supervisor_isolated_from_other_same_city_program(self):
        auth(self.client, self.sup_a)
        resp = self.client.get("/api/v1/shelters/")
        self.assertEqual([s["id"] for s in resp.data],
                         [str(self.shelter_a.id)])
        resp = self.client.get(f"/api/v1/programs/{self.prog_b.slug}/")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.post("/api/v1/shelters/", {
            "name": "Sneaky", "program_slug": self.prog_b.slug},
            format="json")
        self.assertEqual(resp.status_code, 403)
        resp = self.client.get(
            f"/api/v1/programs/{self.prog_b.slug}/members/")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get(
            f"/api/v1/programs/{self.prog_b.slug}/channel-config/")
        self.assertEqual(resp.status_code, 404)
        # Own members list contains only own volunteers.
        resp = self.client.get(
            f"/api/v1/programs/{self.prog_a.slug}/members/")
        self.assertEqual(resp.status_code, 200)
        names = [m["family"]["name"] for m in resp.data]
        self.assertEqual(names, ["North Family"])

    def test_volunteer_isolated_from_other_same_city_program(self):
        auth(self.client, self.vol_a)
        resp = self.client.get("/api/v1/shelters/")
        self.assertEqual([s["id"] for s in resp.data],
                         [str(self.shelter_a.id)])
        resp = self.client.get(f"/api/v1/shelters/{self.shelter_b.id}/")
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get("/api/v1/programs/mine/")
        self.assertEqual([p["slug"] for p in resp.data], [self.prog_a.slug])

    def test_channel_config_isolated_between_same_city_programs(self):
        auth(self.client, self.sup_a)
        resp = self.client.patch(
            f"/api/v1/programs/{self.prog_a.slug}/channel-config/", {
                "whatsapp_enabled": True,
                "whatsapp_display_number": "+1 425 555 0620",
                "whatsapp_access_token": "north-secret-aaaa",
            }, format="json")
        self.assertEqual(resp.status_code, 200)
        auth(self.client, self.sup_b)
        resp = self.client.get(
            f"/api/v1/programs/{self.prog_b.slug}/channel-config/")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data["whatsapp_enabled"])
        self.assertFalse(resp.data["whatsapp_access_token_configured"])
        self.assertEqual(resp.data["whatsapp_display_number"], "")

    def test_signup_links_disambiguate_same_city_programs(self):
        for program, shelter in ((self.prog_a, self.shelter_a),
                                 (self.prog_b, self.shelter_b)):
            resp = self.client.get(
                f"/api/v1/programs/{program.slug}/signup/")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.data["slug"], program.slug)
            self.assertIn(f"/signup/{program.slug}",
                          resp.data["signup_url"])
            self.assertEqual([s["id"] for s in resp.data["shelters"]],
                             [str(shelter.id)])

    @override_settings(
        PUBLIC_BASE_URL="https://api.example.net",
        PUBLIC_SIGNUP_URL="https://join.example.net/signup")
    def test_signup_url_honours_public_signup_url(self):
        # Split-host deploy: signup links go to the web origin,
        # not the API host (where /signup/... 404s).
        self.assertEqual(
            self.prog_a.signup_url(),
            f"https://join.example.net/signup/{self.prog_a.slug}")
        self.assertEqual(
            self.prog_a.signup_url("porchlight"),
            f"https://join.example.net/signup/{self.prog_a.slug}"
            "/porchlight")
