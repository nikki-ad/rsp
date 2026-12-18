from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile

from assignments.models import Assignment, AssignmentSubmission
from language_unit.models import LanguageAssignment, LanguageAssignmentSubmission
from core.attachments import ExtraAttachment
from core import test_uploads_and_dates as fixtures
from core.test_multiple_uploads import image
from core.test_mixed_multipart_uploads import pdf


class SubmissionReplacementTests(TestCase):
    setUpTestData = classmethod(fixtures.UploadTests.setUpTestData.__func__)
    setUp = fixtures.UploadTests.setUp

    def cases(self):
        school = Assignment.objects.create(title="School", teacher=self.teacher, classroom=self.classroom)
        language = LanguageAssignment.objects.create(title="Language", teacher=self.teacher, group=self.group)
        return [(school, AssignmentSubmission, "submit_assignment", "student_assignment_list"),
                (language, LanguageAssignmentSubmission, "submit_language_assignment", "student_language_dashboard")]

    def extras(self, row, field="file"):
        return ExtraAttachment.objects.filter(content_type=ContentType.objects.get_for_model(row),
            object_id=row.pk, field_name=field)

    def test_replace_multiple_files_keep_feedback_and_resubmit_after_delete(self):
        self.client.force_login(self.suser)
        for assignment, model, route, list_route in self.cases():
            with self.subTest(route=route):
                url = reverse(route, args=[assignment.pk])
                response = self.client.post(url, {"answer_text": "old answer", "file": [
                    pdf("old.pdf"), image("old.png"), pdf("old2.pdf")]})
                self.assertEqual(response.status_code, 302)
                row = model.objects.get(assignment=assignment, student=self.student)
                storage = row.file.storage
                old_names = [row.file.name, *self.extras(row).values_list("stored_name", flat=True)]
                self.assertEqual(len(old_names), 3)
                page = self.client.get(url)
                self.assertContains(page, "حذف پاسخ ارسالی")
                self.assertContains(page, "old.pdf")
                row.teacher_feedback = "teacher feedback retained"
                row.feedback_file.save("teacher.pdf", pdf("teacher.pdf"), save=True)
                feedback_name = row.feedback_file.name
                # A text-only change keeps the entire existing file batch.
                self.assertEqual(self.client.post(url, {"answer_text": "edited text"}).status_code, 302)
                row.refresh_from_db()
                self.assertEqual([row.file.name, *self.extras(row).order_by("position").values_list("stored_name", flat=True)],
                                 old_names)
                # A fresh batch replaces, rather than appends to, the old one.
                with self.captureOnCommitCallbacks(execute=True):
                    result = self.client.post(url, {"answer_text": "new answer", "file": [
                        image("new.png"), pdf("new1.pdf"), pdf("new2.pdf")]})
                self.assertEqual(result.status_code, 302)
                row.refresh_from_db()
                new_names = [row.file.name, *self.extras(row).order_by("position").values_list("stored_name", flat=True)]
                self.assertEqual(len(new_names), 3)
                self.assertTrue(all(storage.exists(name) for name in new_names))
                self.assertTrue(all(not storage.exists(name) for name in old_names))
                self.assertEqual(row.teacher_feedback, "teacher feedback retained")
                # Delete only the answer; teacher feedback and attachments remain.
                with self.captureOnCommitCallbacks(execute=True):
                    result = self.client.post(url, {"action": "delete_response"})
                self.assertRedirects(result, url)
                row.refresh_from_db()
                self.assertFalse(row.has_answer)
                self.assertFalse(self.extras(row).exists())
                self.assertTrue(all(not storage.exists(name) for name in new_names))
                self.assertTrue(row.feedback_file.storage.exists(feedback_name))
                self.assertEqual(row.teacher_feedback, "teacher feedback retained")
                self.assertNotContains(self.client.get(reverse(list_route)), "پاسخ ارسال شده")
                self.assertEqual(self.client.post(url, {"file": [pdf("again.pdf"), image("again.png")]}).status_code, 302)
                row.refresh_from_db()
                self.assertTrue(row.has_answer)
                self.assertEqual(self.extras(row).count(), 1)

    def test_delete_unevaluated_response_and_reject_unauthorized_requests(self):
        for assignment, model, route, _ in self.cases():
            url = reverse(route, args=[assignment.pk])
            self.client.force_login(self.suser)
            self.assertEqual(self.client.post(url, {"file": [pdf("a.pdf"), pdf("b.pdf")]}).status_code, 302)
            row = model.objects.get(assignment=assignment)
            self.client.force_login(self.outsider)
            self.assertEqual(self.client.post(url, {"action": "delete_response"}).status_code, 404)
            self.client.force_login(self.tuser)
            self.assertEqual(self.client.post(url, {"action": "delete_response"}).status_code, 403)
            self.client.force_login(self.suser)
            self.assertEqual(self.client.get(url, {"action": "delete_response"}).status_code, 200)
            self.assertTrue(model.objects.filter(pk=row.pk).exists())
            with self.captureOnCommitCallbacks(execute=True):
                result = self.client.post(url, {"action": "delete_response"})
            self.assertEqual(result.status_code, 302)
            self.assertFalse(model.objects.filter(pk=row.pk).exists())
            self.assertFalse(self.extras(row).exists())
            # No empty responses after deletion.
            self.assertEqual(self.client.post(url, {"answer_text": ""}).status_code, 200)
            self.assertFalse(model.objects.filter(assignment=assignment).exists())

    def test_invalid_replacement_does_not_remove_previous_files(self):
        self.client.force_login(self.suser)
        for assignment, model, route, _ in self.cases():
            url = reverse(route, args=[assignment.pk])
            self.client.post(url, {"file": [pdf("keep.pdf"), image("keep.png")]})
            row = model.objects.get(assignment=assignment)
            old_name = row.file.name
            extra_name = self.extras(row).get().stored_name
            result = self.client.post(url, {"file": [pdf("valid.pdf"), SimpleUploadedFile("empty.pdf", b"")]})
            self.assertEqual(result.status_code, 200)
            row.refresh_from_db()
            self.assertEqual(row.file.name, old_name)
            self.assertEqual(self.extras(row).get().stored_name, extra_name)
            self.assertTrue(row.file.storage.exists(old_name))
