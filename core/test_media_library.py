from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser
from messaging.models import Conversation, Message
from core.media_library import inventory, references


class MediaLibraryTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "media"
        self.root.mkdir()
        private = Path(temp.name) / "private"
        private.mkdir()
        settings = override_settings(MEDIA_ROOT=self.root, EXAM_PRIVATE_ROOT=private)
        settings.enable()
        self.addCleanup(settings.disable)
        self.admin = CustomUser.objects.create_superuser(username="admin", password="test")
        self.client.force_login(self.admin)
        (self.root / "used.pdf").write_bytes(b"used")
        (self.root / "unused.pdf").write_bytes(b"unused")
        conversation = Conversation.objects.create(participant_1=self.admin,
            participant_2=CustomUser.objects.create_user(username="other"))
        self.message = Message.objects.create(conversation=conversation, sender=self.admin, file="used.pdf")

    def tokens(self):
        return {r["name"]: r["token"] for r in inventory(references())}

    def test_inventory_and_detach(self):
        rows = {r["name"]: r for r in inventory(references())}
        self.assertTrue(rows["used.pdf"]["references"])
        self.assertFalse(rows["unused.pdf"]["references"])
        url = reverse("admin:core_medialibrary_delete_file", args=[rows["used.pdf"]["token"]])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, {"confirm": "yes"})
        self.assertFalse((self.root / "used.pdf").exists())
        self.message.refresh_from_db()
        self.assertFalse(self.message.file)

    def test_delete_unused_requires_confirmation(self):
        url = reverse("admin:core_medialibrary_delete_file", args=[self.tokens()["unused.pdf"]])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue((self.root / "unused.pdf").exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url, {"confirm": "yes"}).status_code, 302)
        self.assertFalse((self.root / "unused.pdf").exists())

    def test_file_and_admin_permissions(self):
        token = self.tokens()["used.pdf"]
        url = reverse("admin:core_medialibrary_file", args=[token])
        response = self.client.get(url)
        self.assertEqual(b"".join(response.streaming_content), b"used")
        response.close()
        staff = CustomUser.objects.create_user(username="staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_changed_file_is_not_deleted(self):
        token = self.tokens()["unused.pdf"]
        (self.root / "unused.pdf").write_bytes(b"different content")
        self.client.post(reverse("admin:core_medialibrary_delete_file", args=[token]), {"confirm": "yes"})
        self.assertTrue((self.root / "unused.pdf").exists())

    def test_admin_inventory_page(self):
        response = self.client.get(reverse("admin:core_medialibrary_changelist"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "used.pdf")
        self.assertContains(response, "unused.pdf")

    def test_bulk_confirmation_and_delete(self):
        tokens = list(self.tokens().values())
        url = reverse("admin:core_medialibrary_bulk_delete")
        self.assertEqual(self.client.post(url, {"tokens": tokens}).status_code, 200)
        self.assertTrue((self.root / "used.pdf").exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url, {"tokens": tokens, "confirm": "yes"}).status_code, 302)
        self.assertFalse((self.root / "used.pdf").exists())
        self.assertFalse((self.root / "unused.pdf").exists())

    def test_filters(self):
        url = reverse("admin:core_medialibrary_changelist")
        for scope, present, absent in [("used", "used.pdf", "unused.pdf"), ("unused", "unused.pdf", "used.pdf")]:
            response = self.client.get(url, {"scope": scope})
            self.assertEqual(response.status_code, 200)
            names = [row["name"] for row in response.context["page"].object_list]
            self.assertIn(present, names)
            self.assertNotIn(absent, names)
