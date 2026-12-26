import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase

from silk import models
from silk.config import SilkyConfig
from silk.middleware import silky_reverse

from .factories import RequestMinFactory


class TestViewClearDB(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        SilkyConfig().SILKY_AUTHENTICATION = False
        SilkyConfig().SILKY_AUTHORISATION = False

    def test_clear_all(self):
        RequestMinFactory.create()
        self.assertEqual(models.Request.objects.count(), 1)
        response = self.client.post(silky_reverse("cleardb"), {"clear_all": "on"})
        self.assertTrue(response.status_code == 200)
        self.assertEqual(models.Request.objects.count(), 0)


class TestViewClearDBAndDeleteProfiles(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        SilkyConfig().SILKY_AUTHENTICATION = False
        SilkyConfig().SILKY_AUTHORISATION = False
        SilkyConfig().SILKY_DELETE_PROFILES = True

    def test_clear_all_and_delete_profiles(self):
        RequestMinFactory.create()
        self.assertEqual(models.Request.objects.count(), 1)
        response = self.client.post(silky_reverse("cleardb"), {"clear_all": "on"})
        self.assertTrue(response.status_code == 200)
        self.assertEqual(models.Request.objects.count(), 0)


class TestViewClearDBKeepsOtherFiles(TestCase):
    # Separate class because TRUNCATE commits implicitly on MySQL. That drops the savepoint
    # TestCase uses to isolate tests, so a second test in the same class would fail.
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        SilkyConfig().SILKY_AUTHENTICATION = False
        SilkyConfig().SILKY_AUTHORISATION = False
        SilkyConfig().SILKY_DELETE_PROFILES = True

    def test_delete_profiles_keeps_other_files(self):
        with tempfile.TemporaryDirectory() as media_root:
            profile = Path(media_root, "a7bd4e0c-6f4c-4e59-b0f5-0f2ad9d9a0ee.prof")
            upload = Path(media_root, "avatars", "alice.png")
            document = Path(media_root, "report.pdf")
            upload.parent.mkdir()
            for path in (profile, upload, document):
                path.write_bytes(b"content")

            with patch.object(SilkyConfig(), "SILKY_PYTHON_PROFILER_RESULT_PATH", media_root):
                response = self.client.post(silky_reverse("cleardb"), {"clear_all": "on"})

            self.assertEqual(response.status_code, 200)
            self.assertFalse(profile.exists())
            self.assertTrue(upload.exists())
            self.assertTrue(document.exists())
