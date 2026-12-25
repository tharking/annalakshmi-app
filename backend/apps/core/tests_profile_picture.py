"""Optional profile picture: Profile-page only, adults only,
never required at signup, removed file actually deleted."""
import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework.authtoken.models import Token

from .tests import AnnalakshmiAPITestCase, make_family, make_user


def png_bytes(color=(75, 30, 110)):
    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), color).save(buffer, format="PNG")
    return buffer.getvalue()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ProfilePictureTests(AnnalakshmiAPITestCase):
    def setUp(self):
        self.user = make_user("+14255550120", "Priya Sharma")
        self.family, self.member = make_family(
            "Sharma", phone="+14255550120", user=self.user)
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}")

    def _upload(self, name="me.png", data=None, content_type="image/png"):
        return self.client.post(
            "/api/v1/me/profile-picture/",
            {"image": SimpleUploadedFile(
                name, data if data is not None else png_bytes(),
                content_type=content_type)},
            format="multipart")

    def test_upload_change_remove_round_trip(self):
        self.assertIsNone(
            self.client.get("/api/v1/auth/me/").data[
                "profile_picture_url"])
        response = self._upload()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("profile-pictures/",
                      response.data["profile_picture_url"])
        self.user.refresh_from_db()
        first_name = self.user.profile_picture.name
        self.assertTrue(
            self.user.profile_picture.storage.exists(first_name))

        response = self._upload(data=png_bytes((122, 31, 43)))
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertFalse(
            self.user.profile_picture.storage.exists(first_name))

        response = self.client.delete("/api/v1/me/profile-picture/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["profile_picture_url"])
        self.user.refresh_from_db()
        self.assertFalse(self.user.profile_picture)

    def test_rejects_non_image_and_missing_file(self):
        response = self._upload(
            name="me.png", data=b"not an image")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/api/v1/me/profile-picture/", {}, format="multipart")
        self.assertEqual(response.status_code, 400)

    def test_minor_member_cannot_have_profile_picture(self):
        self.member.is_minor_override = True
        self.member.save(update_fields=["is_minor_override"])
        response = self._upload()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"],
                         "minor_profile_picture")

    def test_anonymous_cannot_upload(self):
        self.client.credentials()
        self.assertEqual(self._upload().status_code, 401)
