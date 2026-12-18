from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from pypdf import PdfWriter

from assignments.models import Assignment, AssignmentSubmission
from cafeteria.models import CafeteriaReservation
from cafeteria.forms import CafeteriaReceiptUploadForm
from accounts.forms import ProfileForm
from dashboard.forms import ReportCardForm
from django import forms
from core.attachments import ExtraAttachment, MultipleFileInput
from core.test_multiple_uploads import image
from core import test_uploads_and_dates as fixtures
from language_unit.models import LanguageAssignment, LanguageAssignmentSubmission, LanguageMaterial
from materials.models import EducationalMaterial
from messaging.models import Conversation
from notifications.models import Announcement
from reports.models import ReportCardPeriod, StudentReportCard


def pdf(name):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    out = BytesIO()
    writer.write(out)
    return SimpleUploadedFile(name, out.getvalue(), content_type="application/pdf")


def mixed():
    return [pdf("one.pdf"), pdf("two.pdf"), image("three.png"), image("four.png")]


class MixedMultipartTests(TestCase):
    setUpTestData = classmethod(fixtures.UploadTests.setUpTestData.__func__)
    setUp = fixtures.UploadTests.setUp

    def assert_files(self, parent, field, expected):
        primary = getattr(parent, field)
        ct = ContentType.objects.get_for_model(parent)
        extras = ExtraAttachment.objects.filter(
            content_type=ct, object_id=parent.pk, field_name=field
        ).order_by("position")
        names = [Path(primary.name).name] + [Path(item.stored_name).name for item in extras]
        self.assertEqual(len(names), len(expected))
        # Verify the exact bytes saved, allowing storage-generated collision suffixes.
        with primary.open("rb") as stream:
            self.assertEqual(stream.read(), expected[0])
        for item, content in zip(extras, expected[1:]):
            with item.storage().open(item.stored_name, "rb") as stream:
                self.assertEqual(stream.read(), content)
        return extras

    def post_files(self, route, args, data, field="file", files=None):
        url = reverse(route, args=args)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertIn('multiple', str(page.context["form"][field]))
        self.assertIn('data-multiple-uploads', str(page.context["form"][field]))
        files = files if files is not None else mixed()
        expected = [file.read() for file in files]
        for file in files:
            file.seek(0)
        response = self.client.post(url, {**data, field: files})
        self.assertEqual(response.status_code, 302, getattr(response.context, "form", None))
        return expected

    def test_messages_pdf_only_image_only_and_mixed_real_http_posts(self):
        conversation = Conversation.objects.create(participant_1=self.tuser, participant_2=self.suser)
        self.client.force_login(self.tuser)
        for files in ([pdf("a.pdf"), pdf("b.pdf")], [image("a.png"), image("b.png")], mixed()):
            expected = self.post_files("chat_view", [conversation.pk], {"text": "test"}, files=files)
            message = conversation.messages.latest("created_at")
            extras = self.assert_files(message, "file", expected)
            self.client.force_login(self.suser)
            for extra in extras:
                url = reverse("download_extra_attachment", args=[extra.pk])
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                response.close()
            link = reverse("download_attachment_bundle", args=[extras.first().pk])
            response = self.client.get(link)
            with ZipFile(BytesIO(b"".join(response.streaming_content))) as zipped:
                self.assertEqual([zipped.read(name) for name in zipped.namelist()], expected)
            response.close()
            self.client.force_login(self.outsider)
            self.assertEqual(self.client.get(link).status_code, 403)
            self.client.force_login(self.tuser)
        self.assertEqual(conversation.messages.count(), 3)

    def test_teacher_and_manager_assignments_and_materials(self):
        manager = get_user_model().objects.create_user(username="upload_manager", role="school_manager")
        for user in (self.tuser, manager):
            self.client.force_login(user)
            title = user.username
            expected = self.post_files("create_assignment", [self.classroom.pk], {"title": title})
            self.assert_files(Assignment.objects.get(title=title), "file", expected)
            expected = self.post_files("create_class_material", [self.classroom.pk],
                {"title": title, "content_type": "file"})
            self.assert_files(EducationalMaterial.objects.get(title=title), "file", expected)

    def test_language_content_and_school_and_language_submissions(self):
        self.client.force_login(self.tuser)
        expected = self.post_files("create_language_assignment", [self.group.pk], {"title": "Language"})
        item = LanguageAssignment.objects.get(title="Language")
        self.assert_files(item, "file", expected)
        expected = self.post_files("create_language_material", [self.group.pk], {"title": "Lesson", "content_type": "file"})
        self.assert_files(LanguageMaterial.objects.get(title="Lesson"), "file", expected)
        school = Assignment.objects.create(title="School", teacher=self.teacher, classroom=self.classroom)
        self.client.force_login(self.suser)
        expected = self.post_files("submit_assignment", [school.pk], {"answer_text": "answer"})
        submission = AssignmentSubmission.objects.get(assignment=school, student=self.student)
        self.assert_files(submission, "file", expected)
        expected = self.post_files("submit_language_assignment", [item.pk], {"answer_text": "answer"})
        langs = LanguageAssignmentSubmission.objects.get(assignment=item, student=self.student)
        self.assert_files(langs, "file", expected)
        self.client.force_login(self.tuser)
        expected = self.post_files("evaluate_submission", [submission.pk],
            {"feedback_type": "file", "teacher_feedback": "reply"}, field="feedback_file")
        self.assert_files(submission.__class__.objects.get(pk=submission.pk), "feedback_file", expected)
        expected = self.post_files("language_submission_feedback", [langs.pk],
            {"feedback_type": "file", "teacher_feedback": "reply"}, field="feedback_file")
        self.assert_files(langs.__class__.objects.get(pk=langs.pk), "feedback_file", expected)

    def test_notice_accepts_pdf_and_images(self):
        manager = get_user_model().objects.create_user(username="docs_manager", role="school_manager")
        self.client.force_login(manager)
        expected = self.post_files("announcement_create", [], {
            "title": "Notice", "message": "Read", "audience": "all",
            "publish_at": "1405/07/11 08:00", "is_active": "on"}, field="image")
        notice = Announcement.objects.get(title="Notice")
        self.assert_files(notice, "image", expected)
        response = self.client.get(reverse("download_document_primary", args=["announcement", notice.pk]))
        self.assertEqual(b"".join(response.streaming_content), expected[0])
        response.close()

    def test_excluded_uploads_keep_existing_widgets_and_media_types(self):
        # The previous release already had native multiple widgets. Do not
        # introduce the new repeated picker or expand accepted types here.
        for form, field in (
            (ProfileForm(instance=self.suser), "avatar"),
            (CafeteriaReceiptUploadForm(), "receipt_image"),
            (ReportCardForm(), "file"),
        ):
            with self.subTest(form=type(form).__name__):
                self.assertIs(type(form.fields[field].widget), MultipleFileInput)
                self.assertNotIn("data-multiple-uploads", str(form[field]))
                self.assertNotIn("افزودن فایل دیگر", form.fields[field].help_text)
                self.assertNotIn("multiple-uploads.js", str(form.media))
        self.assertIsInstance(CafeteriaReceiptUploadForm().fields["receipt_image"], forms.ImageField)
        self.assertIsInstance(ProfileForm().fields["avatar"], forms.ImageField)
        self.assertEqual(ReportCardForm().fields["file"].widget.attrs["accept"], ".pdf,.jpg,.jpeg,.png,.webp")
        self.assertEqual(ProfileForm().fields["avatar"].widget.attrs["accept"], "image/jpeg,image/png,image/webp")

    def test_excluded_uploads_preserve_normal_pdf_report_and_image_receipt(self):
        manager = get_user_model().objects.create_user(username="legacy_manager", role="school_manager")
        self.client.force_login(manager)
        period = ReportCardPeriod.objects.create(title="Term", academic_year=self.year)
        url = reverse("report_card_create")
        page = self.client.get(url)
        self.assertNotIn("data-multiple-uploads", str(page.context["form"]["file"]))
        response = self.client.post(url, {
            "period": str(period.pk), "student": str(self.student.pk), "is_active": "on",
            "file": pdf("report.pdf"),
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(StudentReportCard.objects.get(period=period).file.name.endswith(".pdf"))
        self.client.force_login(self.suser)
        reservation = CafeteriaReservation.objects.create(student=self.student, final_amount=100)
        url = reverse("cafeteria_upload_receipt", args=[reservation.pk])
        page = self.client.get(url)
        self.assertNotIn("data-multiple-uploads", str(page.context["form"]["receipt_image"]))
        response = self.client.post(url, {"receipt_image": pdf("not-an-image.pdf")})
        self.assertEqual(response.status_code, 200)
        self.assertIn("receipt_image", response.context["form"].errors)
        reservation.refresh_from_db()
        self.assertFalse(reservation.receipt_image)
        self.assertEqual(reservation.payment_status, "pending")
        response = self.client.post(url, {"receipt_image": image("receipt.png")})
        self.assertEqual(response.status_code, 302)
        reservation.refresh_from_db()
        self.assertTrue(reservation.receipt_image.name.endswith(".png"))
        self.assertEqual(reservation.payment_status, "receipt_pending")
        profile = ProfileForm({"first_name": self.suser.first_name, "last_name": self.suser.last_name, "email": self.suser.email},
                              {"avatar": pdf("not-an-avatar.pdf")}, instance=self.suser)
        self.assertFalse(profile.is_valid())
        self.assertIn("avatar", profile.errors)

    def test_invalid_extra_report_extension_and_notice_pdf_rejected(self):
        manager = get_user_model().objects.create_user(username="invalid_manager", role="school_manager")
        self.client.force_login(manager)
        period = ReportCardPeriod.objects.create(title="Term", academic_year=self.year)
        response = self.client.post(reverse("report_card_create"), {
            "period": str(period.pk), "student": str(self.student.pk), "is_active": "on",
            "file": [pdf("good.pdf"), SimpleUploadedFile("bad.html", b"<html>bad</html>")]})
        self.assertEqual(response.status_code, 200)
        self.assertIn("file", response.context["form"].errors)
        self.assertFalse(StudentReportCard.objects.exists())
        response = self.client.post(reverse("announcement_create"), {
            "title": "Notice", "message": "Read", "audience": "all",
            "publish_at": "1405/07/11 08:00", "is_active": "on",
            "image": [pdf("good.pdf"), SimpleUploadedFile("bad.pdf", b"not PDF")]})
        self.assertEqual(response.status_code, 200)
        self.assertIn("image", response.context["form"].errors)
        self.assertFalse(Announcement.objects.exists())

    def test_language_online_teacher_compatibility_is_preserved(self):
        from dashboard.forms import LanguageOnlineClassForm
        from accounts.models import TeacherProfile
        from accounts.choices import Role
        # The live compatibility fix accepts both legacy teacher profile IDs
        # and user IDs, including a teacher whose profile is created on save.
        new_teacher = get_user_model().objects.create_user(
            username="compatibility_teacher", role=Role.TEACHER
        )
        self.assertFalse(TeacherProfile.objects.filter(user=new_teacher).exists())
        form = LanguageOnlineClassForm({
            "title": "Language compatibility", "academic_year": str(self.year.pk),
            "provider": "skyroom", "skyroom_url": "https://skyroom.example/room",
            "students": [str(self.student.pk)],
            "teachers": [str(self.teacher.pk), str(new_teacher.pk)], "is_active": "on",
        })
        self.assertTrue(form.is_valid(), form.errors)
        online = form.save()
        self.assertEqual(set(online.teachers.values_list("user_id", flat=True)),
                         {self.tuser.pk, new_teacher.pk})

    def test_operator_downloads_respect_supervised_class(self):
        operator = get_user_model().objects.create_user(username="upload_operator", role="operator")
        self.client.force_login(self.tuser)
        expected = self.post_files("create_assignment", [self.classroom.pk], {"title": "Scoped"})
        extras = self.assert_files(Assignment.objects.get(title="Scoped"), "file", expected)
        url = reverse("download_extra_attachment", args=[extras.first().pk])
        self.client.force_login(operator)
        self.assertEqual(self.client.get(url).status_code, 404)
        operator.supervised_classrooms.add(self.classroom)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        response.close()
