from tempfile import TemporaryDirectory
from pathlib import Path
from io import BytesIO

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser
from cafeteria.forms import CafeteriaReceiptUploadForm
from messaging.forms import MessageForm
from messaging.models import Conversation
from core.attachments import ExtraAttachment


def upload(name, content=b"sample"):
    return SimpleUploadedFile(name, content)


def image(name):
    stream = BytesIO()
    Image.new("RGB", (2, 2), "white").save(stream, format="PNG")
    return upload(name, stream.getvalue())


class MultipleUploadTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = override_settings(MEDIA_ROOT=self.temp.name)
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        self.sender = CustomUser.objects.create_user(username="sender")
        self.recipient = CustomUser.objects.create_user(username="recipient")
        self.other = CustomUser.objects.create_user(username="other")
        self.conversation = Conversation.objects.create(
            participant_1=self.sender, participant_2=self.recipient,
        )

    def test_one_message_stores_all_files_and_limits_download_to_participants(self):
        form = MessageForm({"text": ""}, {"file": [upload("one.pdf"), upload("two.pdf"), upload("three.pdf")]})
        self.assertTrue(form.is_valid(), form.errors)
        message = form.save(commit=False)
        message.sender = self.sender
        message.conversation = self.conversation
        message.save()
        form.save_attachments(message)
        self.assertEqual(self.conversation.messages.count(), 1)
        extras = ExtraAttachment.objects.order_by("position")
        self.assertEqual(extras.count(), 2)
        url = reverse("download_extra_attachment", args=[extras.first().pk])
        self.client.force_login(self.recipient)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"sample")
        response.close()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_invalid_second_image_is_rejected(self):
        form = CafeteriaReceiptUploadForm({}, {"receipt_image": [image("one.png"), upload("bad.png", b"invalid")]})
        self.assertFalse(form.is_valid())
        self.assertIn("receipt_image", form.errors)

    def test_clearing_primary_removes_extra_files(self):
        form = MessageForm({"text": "hello"}, {"file": [upload("one.pdf"), upload("two.pdf")]})
        self.assertTrue(form.is_valid(), form.errors)
        message = form.save(commit=False)
        message.sender, message.conversation = self.sender, self.conversation
        message.save()
        form.save_attachments(message)
        edit = MessageForm({"text": "hello", "file-clear": "on"}, {}, instance=message)
        self.assertTrue(edit.is_valid(), edit.errors)
        edit.save()
        self.assertFalse(ExtraAttachment.objects.exists())

    def test_parent_deletion_removes_extra_records(self):
        form = MessageForm({"text": "hello"}, {"file": [upload("one.pdf"), upload("two.pdf")]})
        self.assertTrue(form.is_valid(), form.errors)
        message = form.save(commit=False)
        message.sender, message.conversation = self.sender, self.conversation
        message.save()
        form.save_attachments(message)
        self.assertEqual(ExtraAttachment.objects.count(), 1)
        message.delete()
        self.assertFalse(ExtraAttachment.objects.exists())
