"""Student answer lifecycle, independent of teacher feedback."""
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from core.attachments import ExtraAttachment


def answer_extras(submission):
    return ExtraAttachment.objects.filter(
        content_type=ContentType.objects.get_for_model(submission),
        object_id=submission.pk, field_name="file",
    )


def delete_primary_after_commit(model, storage, name):
    if not name:
        return

    def cleanup():
        # Avoid deleting a legacy file referenced by another response.
        if not model.objects.filter(file=name).exists() and not ExtraAttachment.objects.filter(
            content_type=ContentType.objects.get_for_model(model), field_name="file",
            stored_name=name,
        ).exists():
            storage.delete(name)

    transaction.on_commit(cleanup, robust=True)


@transaction.atomic
def save_answer(form, submission, old_name, assignment, student, user):
    """A newly selected batch replaces every old answer file. Text-only edits keep it."""
    item = form.save(commit=False)
    item.assignment, item.student = assignment, student
    if submission is None:
        item.created_by = user
        item.save()
    else:
        item.save(update_fields=["answer_text", "file", "updated_at"])
        if form.files.getlist("file") or form.cleaned_data.get("file") is False:
            answer_extras(item).delete()
            if old_name != item.file.name:
                delete_primary_after_commit(type(item), item.file.storage, old_name)
    form.save_attachments(item)
    return item


@transaction.atomic
def delete_answer(submission):
    """Remove only the student's content; keep any existing teacher assessment."""
    if submission is None:
        return
    old_name, storage = submission.file.name, submission.file.storage
    if submission.has_feedback or getattr(submission, "evaluation", None):
        answer_extras(submission).delete()
        submission.answer_text = ""
        submission.file = None
        submission.save(update_fields=["answer_text", "file", "updated_at"])
    else:
        # The generic attachment deletion signal removes the remaining answer files.
        submission.delete()
    delete_primary_after_commit(type(submission), storage, old_name)
