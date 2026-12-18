from core.attachments import MultipleUploadsMixin
from django import forms

from .models import Message


class MessageForm(MultipleUploadsMixin, forms.ModelForm):

    class Meta:
        model = Message

        fields = [
            "text",
            "file",
        ]

        widgets = {"text": forms.Textarea(attrs={"rows": 2, "placeholder": "پیام خود را بنویسید…"})}
        labels = {
            "text": "پیام",
            "file": "پیوست‌ها (PDF، عکس و سایر فایل‌ها)",
        }

    def clean(self):
        cleaned_data = super().clean()

        text = cleaned_data.get("text")
        file = cleaned_data.get("file")

        if not text and not file:
            raise forms.ValidationError(
                "حداقل متن پیام یا یک فایل باید ارسال شود."
            )

        return cleaned_data