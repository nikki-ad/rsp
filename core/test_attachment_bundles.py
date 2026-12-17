from io import BytesIO
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser
from core.attachments import ExtraAttachment
from messaging.forms import MessageForm
from messaging.models import Conversation


class AttachmentBundleTests(TestCase):
    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.sender = CustomUser.objects.create_user(username="sender")
        self.recipient = CustomUser.objects.create_user(username="recipient")
        self.other = CustomUser.objects.create_user(username="other")
        self.conversation = Conversation.objects.create(participant_1=self.sender, participant_2=self.recipient)
        files = [SimpleUploadedFile(f"{n}.pdf", str(n).encode()) for n in range(3)]
        form = MessageForm({"text": "test"}, {"file": files})
        self.assertTrue(form.is_valid(), form.errors)
        message = form.save(commit=False)
        message.sender, message.conversation = self.sender, self.conversation
        message.save()
        form.save_attachments(message)
        self.url = reverse("download_attachment_bundle", args=[ExtraAttachment.objects.first().pk])

    def test_bundle_contains_primary_and_extras(self):
        self.client.force_login(self.recipient)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = b"".join(response.streaming_content)
        response.close()
        with ZipFile(BytesIO(data)) as archive:
            self.assertEqual(len(archive.namelist()), 3)
            self.assertEqual({archive.read(name) for name in archive.namelist()}, {b"0", b"1", b"2"})

    def test_other_user_cannot_download(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_attachment_templates_compile(self):
        from django.template.loader import get_template
        for name in ["accounts/student_dashboard.html","assignments/attachments.html","assignments/evaluate_submission.html","cafeteria/pending_receipts.html","assignments/submissions.html","dashboard/classroom_content.html","dashboard/report_card_students.html","language_unit/assignment_attachments.html","language_unit/student_dashboard.html","materials/student_material_list.html","language_unit/submissions.html","language_unit/material_attachment.html","materials/attachments.html","messaging/chat.html","reports/student_report_cards.html","online_exams/take.html","reports/operator_report_cards.html","online_exams/detail.html","components/teacher_feedback.html"]:
            with self.subTest(template=name):
                get_template(name)
