from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, FileResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from pathlib import Path

from accounts.permissions import is_operator, is_school_admin
from .attachments import ExtraAttachment


@login_required
@never_cache
def download_extra(request, attachment_id):
    attachment = get_object_or_404(ExtraAttachment.objects.select_related("content_type"), pk=attachment_id)
    model = attachment.content_type.model_class()
    if model is None:
        raise Http404
    parent = get_object_or_404(model, pk=attachment.object_id)
    authorize_attachment(request, parent, attachment.field_name)
    try:
        stream = attachment.storage().open(attachment.stored_name, "rb")
    except FileNotFoundError as error:
        raise Http404 from error
    return FileResponse(stream, as_attachment=True, filename=Path(attachment.stored_name).name)

def authorize_attachment(request, parent, name):
    model = type(parent)
    label = model._meta.label_lower
    user = request.user
    # Admin-site access uses the same model permission as the admin page.
    if is_operator(user) and label not in {
        "assignments.assignment", "materials.educationalmaterial",
        "language_unit.languagematerial", "language_unit.languageassignment",
        "reports.studentreportcard", "notifications.announcement", "accounts.customuser",
    }:
        raise PermissionDenied
    admin_access = not is_operator(user) and user.is_staff and user.has_perm(f"{model._meta.app_label}.view_{model._meta.model_name}")
    if not admin_access:
        if label == "assignments.assignment" and name in {"file", "image", "video"}:
            from assignments.views import download_assignment_file
            response = download_assignment_file(request, parent.pk, name)
        elif label == "materials.educationalmaterial" and name == "file":
            from materials.views import download_material
            response = download_material(request, parent.pk)
        elif label == "language_unit.languagematerial" and name == "file":
            from language_unit.views import download_language_material
            response = download_language_material(request, parent.pk)
        elif label == "language_unit.languageassignment" and name in {"file", "image", "video"}:
            from language_unit.views import download_language_assignment
            response = download_language_assignment(request, parent.pk, name)
        elif label in {"assignments.assignmentsubmission", "language_unit.languageassignmentsubmission"} and name in {"file", "feedback_file"}:
            from core.feedback_access import authorized_submission
            authorized_submission(request, model, parent.pk, language=label.startswith("language_unit."))
            response = None
        elif label == "messaging.message" and name == "file":
            if user.pk not in (parent.conversation.participant_1_id, parent.conversation.participant_2_id):
                raise PermissionDenied
            response = None
        elif label == "reports.studentreportcard" and name == "file":
            from reports.views import download_report_card
            response = download_report_card(request, parent.pk)
        elif label == "online_exams.exam" and name == "question_pdf":
            from online_exams.views import pdf
            response = pdf(request, parent.pk)
        elif label == "accounts.customuser" and name == "avatar":
            if user.pk != parent.pk and not is_school_admin(user):
                raise PermissionDenied
            response = None
        elif label == "notifications.announcement" and name == "image":
            from notifications.announcements import announcements_for
            if not (is_school_admin(user) or (is_operator(user) and parent.created_by_id == user.pk)
                    or announcements_for(user).filter(pk=parent.pk).exists()):
                raise PermissionDenied
            response = None
        elif label == "cafeteria.cafeteriareservation" and name == "receipt_image":
            from accounts.choices import Role
            if not (is_school_admin(user) or user.role == Role.FINANCE or parent.student.user_id == user.pk):
                raise PermissionDenied
            response = None
        else:
            raise PermissionDenied
        if response is not None:
            status = response.status_code
            response.close()
            if status != 200:
                raise PermissionDenied

@login_required
@never_cache
def download_bundle(request, attachment_id):
    from tempfile import SpooledTemporaryFile
    from zipfile import ZipFile, ZIP_STORED
    from shutil import copyfileobj
    from django.utils.text import get_valid_filename

    item = get_object_or_404(ExtraAttachment.objects.select_related("content_type"), pk=attachment_id)
    model = item.content_type.model_class()
    if model is None:
        raise Http404
    parent = get_object_or_404(model, pk=item.object_id)
    authorize_attachment(request, parent, item.field_name)
    extras = ExtraAttachment.objects.filter(content_type=item.content_type,
        object_id=item.object_id, field_name=item.field_name).order_by("position", "pk")
    primary = getattr(parent, item.field_name)
    files = []
    if primary:
        files.append((primary.name, primary.storage, primary.name))
    for extra in extras:
        files.append((extra.stored_name, extra.storage(), extra.stored_name))
    if not files:
        raise Http404
    output = SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    used = set()
    try:
        with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            for name, storage, stored in files:
                basename = Path(name.replace(chr(92), "/")).name
                basename = get_valid_filename(basename) or "attachment"
                stem, suffix = Path(basename).stem, Path(basename).suffix
                candidate, n = basename, 1
                while candidate.casefold() in used:
                    candidate = f"{stem}_{n}{suffix}"
                    n += 1
                used.add(candidate.casefold())
                with storage.open(stored, "rb") as source, archive.open(candidate, "w", force_zip64=True) as dest:
                    copyfileobj(source, dest, length=1024 * 1024)
        output.seek(0)
    except FileNotFoundError as error:
        output.close()
        raise Http404("یکی از فایل‌ها در دسترس نیست.") from error
    except Exception:
        output.close()
        raise
    return FileResponse(output, as_attachment=True, filename="attachments.zip", content_type="application/zip")


@login_required
@never_cache
def download_bundle_primary(request, attachment_id):
    item = get_object_or_404(ExtraAttachment.objects.select_related("content_type"), pk=attachment_id)
    model = item.content_type.model_class()
    if model is None:
        raise Http404
    parent = get_object_or_404(model, pk=item.object_id)
    authorize_attachment(request, parent, item.field_name)
    primary = getattr(parent, item.field_name)
    if not primary:
        raise Http404
    try:
        stream = primary.storage.open(primary.name, "rb")
    except FileNotFoundError as error:
        raise Http404 from error
    return FileResponse(stream, as_attachment=True, filename=Path(primary.name).name)


@login_required
@never_cache
def download_document_primary(request, kind, object_id):
    """Primary PDF/image links use the same permission checks as extras."""
    if kind == "announcement":
        from notifications.models import Announcement
        model, field_name = Announcement, "image"
    elif kind == "receipt":
        from cafeteria.models import CafeteriaReservation
        model, field_name = CafeteriaReservation, "receipt_image"
    else:
        raise Http404
    from core.uploads import attachment_response
    parent = get_object_or_404(model, pk=object_id)
    authorize_attachment(request, parent, field_name)
    return attachment_response(getattr(parent, field_name))
