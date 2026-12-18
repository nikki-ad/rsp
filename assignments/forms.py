from core.attachments import MultipleUploadsMixin
from django import forms
from core.feedback_forms import TeacherFeedbackFormMixin
from core.uploads import AssignmentContentFormMixin

from .models import Assignment, AssignmentSubmission

class AssignmentCreateForm(MultipleUploadsMixin, AssignmentContentFormMixin, forms.ModelForm):

    class Meta:
        model = Assignment

        fields = [
            "title",
            "description",
            "file", "image", "video",
        ]

        labels = {
            "title": "عنوان تکلیف",
            "description": "توضیحات",
            "file": "پیوست‌های تکلیف (PDF، عکس و سایر فایل‌ها)",
        }

class AssignmentSubmissionForm(MultipleUploadsMixin, forms.ModelForm):

    class Meta:
        model = AssignmentSubmission

        fields = [
            "answer_text",
            "file",
        ]

        labels = {
            "answer_text": "متن پاسخ",
            "file": "پیوست‌های پاسخ (PDF، عکس و سایر فایل‌ها)",
        }

    def clean(self):
        data = super().clean()
        if not (data.get("answer_text") or "").strip() and not data.get("file"):
            raise forms.ValidationError("حداقل متن پاسخ یا یک فایل ارسال کنید.")
        return data



class AssignmentEvaluationForm(MultipleUploadsMixin, TeacherFeedbackFormMixin, forms.ModelForm):

    class Meta:
        model = AssignmentSubmission

        fields = [
            "evaluation",
            "feedback_type",
            "teacher_feedback",
            "feedback_file",
        ]

        labels = {
            "evaluation": "ارزیابی توصیفی",
            "teacher_feedback": "بازخورد معلم",
        }
