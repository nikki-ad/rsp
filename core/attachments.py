"""Multiple uploads while retaining the existing primary file fields."""
from pathlib import Path
import uuid

from django import forms
from django.contrib.contenttypes.models import ContentType
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .uploads import AttachmentFormMixin, VIDEO_EXTENSIONS, validate_video


class ExtraAttachment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField()
    field_name = models.CharField(max_length=80)
    stored_name = models.CharField(max_length=500)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        app_label = "core"
        indexes = [models.Index(fields=["content_type", "object_id"], name="extra_attachment_parent")]

    def storage(self):
        model = self.content_type.model_class()
        return model._meta.get_field(self.field_name).storage


# Keep the existing upload widgets, accepted media and workflows for these
# three models. The new repeat-selection UI is intentionally not enabled.
LEGACY_UPLOAD_MODELS = frozenset({
    "accounts.customuser",
    "cafeteria.cafeteriareservation",
    "reports.studentreportcard",
})


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class EnhancedMultipleFileInput(MultipleFileInput):
    class Media:
        js = ("js/multiple-uploads.js",)


class MultipleUploadsMixin:
    """Keep the first file in the existing field and store the remaining files separately."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._extra_uploads = {}
        enhanced = self.instance._meta.label_lower not in LEGACY_UPLOAD_MODELS
        for name, field in self.fields.items():
            if not isinstance(field, forms.FileField):
                continue
            attrs = field.widget.attrs.copy()
            if enhanced:
                attrs.update({"multiple": True, "data-multiple-uploads": "1"})
                field.widget = EnhancedMultipleFileInput(attrs=attrs)
                hint = "چند فایل را با هم انتخاب کنید یا با افزودن فایل دیگر، انتخاب‌ها را تکمیل کنید."
                field.help_text = f"{field.help_text} {hint}".strip()
            else:
                field.widget = MultipleFileInput(attrs=attrs)
            field.widget.is_required = field.required
            original_clean = field.clean

            def clean_files(value, initial=None, *, name=name, clean=original_clean):
                if not isinstance(value, (list, tuple)):
                    return clean(value, initial)
                if not value:
                    return clean(None, initial)
                first = clean(value[0], initial)
                extras = []
                for upload in value[1:]:
                    try:
                        extras.append(clean(upload, None))
                    except forms.ValidationError as error:
                        raise forms.ValidationError(
                            [f"{upload.name}: {message}" for message in error.messages]
                        ) from error
                self._extra_uploads[name] = extras
                return first

            field.clean = clean_files

    def clean(self):
        data = super().clean()
        kind = data.get("content_type") or data.get("feedback_type")
        for name, uploads in self._extra_uploads.items():
            if data.get(name) is False:
                continue
            for upload in uploads:
                try:
                    # ModelForm normally validates the primary value only. Apply
                    # the same model validators to every additional upload too.
                    self.instance._meta.get_field(name).run_validators(upload)
                    # Run field-specific form validators such as PDF and avatar validation.
                    validator = getattr(self, "clean_" + name, None)
                    if validator:
                        previous = self.cleaned_data.get(name)
                        self.cleaned_data[name] = upload
                        try:
                            validator()
                        finally:
                            self.cleaned_data[name] = previous
                    if name in {"video", "feedback_file"} or (name == "file" and (isinstance(self, AttachmentFormMixin) or kind in {"image", "video"})):
                        is_video = (name == "video" or
                            Path(upload.name).suffix.lower() in VIDEO_EXTENSIONS or
                            getattr(upload, "content_type", "").startswith("video/") or
                            kind == "video")
                        if is_video:
                            validate_video(upload)
                        if kind == "image":
                            forms.ImageField().clean(upload)
                except forms.ValidationError as error:
                    self.add_error(name, error)
                    break
        return data

    def save_attachments(self, instance):
        if not instance.pk:
            raise ValueError("Save the parent before its attachments.")
        ct = ContentType.objects.get_for_model(instance)
        for name in self.fields:
            if name not in self.cleaned_data:
                continue
            value = self.cleaned_data[name]
            if value is False and isinstance(self.fields[name], forms.FileField):
                ExtraAttachment.objects.filter(content_type=ct, object_id=instance.pk, field_name=name).delete()
            if not value:
                continue
            uploads = self._extra_uploads.get(name, [])
            if not uploads:
                continue
            field = instance._meta.get_field(name)
            existing = ExtraAttachment.objects.filter(content_type=ct, object_id=instance.pk, field_name=name)
            from django.db.models import Max
            position = existing.aggregate(last=Max("position"))["last"] or 0
            for upload in uploads:
                position += 1
                filename = field.generate_filename(instance, upload.name)
                stored = field.storage.save(filename, upload, max_length=500)
                ExtraAttachment.objects.create(content_type=ct, object_id=instance.pk,
                    field_name=name, stored_name=stored, position=position)

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            with transaction.atomic():
                instance.save()
                self.save_m2m()
                self.save_attachments(instance)
        return instance


@receiver(post_delete, sender=ExtraAttachment)
def remove_attachment_file(sender, instance, **kwargs):
    storage = instance.storage()
    name = instance.stored_name
    transaction.on_commit(lambda: storage.delete(name))

# Generic parent links cannot participate in Django's normal cascade.
UPLOAD_PARENTS = {
    "accounts.customuser", "assignments.assignment", "assignments.assignmentsubmission",
    "materials.educationalmaterial", "language_unit.languagematerial",
    "language_unit.languageassignment", "language_unit.languageassignmentsubmission",
    "messaging.message", "reports.studentreportcard", "online_exams.exam",
    "notifications.announcement", "cafeteria.cafeteriareservation",
}


@receiver(post_delete)
def remove_parent_attachments(sender, instance, **kwargs):
    if sender._meta.label_lower in UPLOAD_PARENTS:
        content_type = ContentType.objects.get_for_model(sender)
        ExtraAttachment.objects.filter(content_type=content_type, object_id=instance.pk).delete()
