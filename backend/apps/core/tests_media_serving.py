"""Uploaded cooking/profile photos must actually load on staging:
local media served with DEBUG off, absolute URLs for native apps,
unguessable upload filenames."""
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from apps.accounts.models import profile_picture_upload_to
from apps.core.utils import photo_public_url, public_media_url
from apps.shifts.models import Photo, photo_upload_to


class MediaServingTests(SimpleTestCase):
    def test_local_media_served_with_debug_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "photos" / "2026" / "12" / "abc.jpg"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
            with override_settings(DEBUG=False, MEDIA_ROOT=tmp):
                resp = self.client.get(
                    "/media/photos/2026/12/abc.jpg", secure=True)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(b"".join(resp.streaming_content),
                             b"\xff\xd8\xff\xe0fake-jpeg")

    @override_settings(PUBLIC_BASE_URL="https://backend.example.org")
    def test_relative_media_url_becomes_absolute(self):
        self.assertEqual(
            public_media_url("/media/photos/2026/12/abc.jpg"),
            "https://backend.example.org/media/photos/2026/12/abc.jpg")
        self.assertEqual(public_media_url("https://cdn.example.org/x.jpg"),
                         "https://cdn.example.org/x.jpg")
        photo = Photo(image="photos/2026/12/abc.jpg")
        self.assertEqual(
            photo_public_url(photo),
            "https://backend.example.org/media/photos/2026/12/abc.jpg")

    def test_upload_names_are_unguessable(self):
        for fn, prefix in ((photo_upload_to, "photos/"),
                           (profile_picture_upload_to, "profile-pictures/")):
            name = fn(None, "IMG_1234.JPG")
            self.assertTrue(name.startswith(prefix), name)
            self.assertNotIn("IMG_1234", name)
            self.assertTrue(name.endswith(".jpg"), name)
