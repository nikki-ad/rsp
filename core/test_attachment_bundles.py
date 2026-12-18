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
        self.url = reverse("download_attachment_bundle", args=[ExtraAttachment.objects.order_by("position", "pk").first().pk])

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

    def test_primary_download_and_access(self):
        item = ExtraAttachment.objects.order_by("position", "pk").first()
        url = reverse("download_bundle_primary", args=[item.pk])
        self.client.force_login(self.recipient)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"0")
        response.close()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_individual_download_buttons_render(self):
        from core.templatetags.rsp_attachments import attachment_links
        item = ExtraAttachment.objects.order_by("position", "pk").first()
        html = str(attachment_links(item.content_type.get_object_for_this_type(pk=item.object_id), "file"))
        self.assertIn("data-attachment-downloads", html)
        self.assertIn(reverse("download_bundle_primary", args=[item.pk]), html)
        self.assertIn(reverse("download_attachment_bundle", args=[item.pk]), html)
