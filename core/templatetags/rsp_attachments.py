from django import template
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
import json
from pathlib import PurePosixPath
from django.utils.html import format_html, format_html_join

from core.attachments import ExtraAttachment, LEGACY_UPLOAD_MODELS

register = template.Library()

LABELS = {
    "assignments.assignment": {"file": "دریافت فایل تکلیف", "image": "دریافت عکس تکلیف", "video": "دریافت فیلم تکلیف"},
    "language_unit.languageassignment": {"file": "دریافت فایل تکلیف", "image": "دریافت عکس تکلیف", "video": "دریافت فیلم تکلیف"},
    "assignments.assignmentsubmission": {"file": "دریافت فایل پاسخ", "feedback_file": "دریافت پیوست پاسخ معلم"},
    "language_unit.languageassignmentsubmission": {"file": "دریافت فایل پاسخ", "feedback_file": "دریافت پیوست پاسخ معلم"},
    "materials.educationalmaterial": {"file": "دریافت فایل مطلب"},
    "language_unit.languagematerial": {"file": "دریافت فایل مطلب"},
    "messaging.message": {"file": "دریافت فایل پیام"},
    "reports.studentreportcard": {"file": "دریافت فایل کارنامه"},
    "online_exams.exam": {"question_pdf": "دریافت فایل سؤال‌ها"},
    "notifications.announcement": {"image": "دریافت پیوست‌های اطلاعیه"},
    "cafeteria.cafeteriareservation": {"receipt_image": "دریافت فیش"},
    "accounts.customuser": {"avatar": "دریافت تصاویر پروفایل"},
}


def extras_for(parent):
    if not getattr(parent, "_meta", None) or not parent.pk:
        return ExtraAttachment.objects.none()
    ct = ContentType.objects.get_for_model(parent)
    return ExtraAttachment.objects.filter(content_type=ct, object_id=parent.pk)


@register.filter
def has_extra_attachments(parent, field_name):
    return extras_for(parent).filter(field_name=field_name).exists()


@register.simple_tag
def attachment_links(parent, field_name=""):
    files = extras_for(parent)
    if field_name:
        files = files.filter(field_name=field_name)
    label = getattr(getattr(parent, "_meta", None), "label_lower", "")
    labels = LABELS.get(label, {})
    groups = {}
    for item in files.order_by("field_name", "position", "pk"):
        groups.setdefault(item.field_name, []).append(item)
    links = []
    for name, items in groups.items():
        anchor = items[0]
        title = labels.get(name, "دریافت همه پیوست‌ها")
        downloads = []
        primary = getattr(parent, name, None)
        if primary:
            downloads.append((reverse("download_bundle_primary", args=[anchor.pk]), PurePosixPath(primary.name).name))
        downloads.extend((reverse("download_extra_attachment", args=[item.pk]), PurePosixPath(item.stored_name).name) for item in items)
        urls = [url for url, _ in downloads]
        buttons = format_html(
            '<a class="btn btn-ghost" href="{}">{} (ZIP)</a> '
            '<button type="button" class="btn btn-ghost" data-attachment-downloads="{}">دانلود جداگانه فایل‌ها</button>',
            reverse("download_attachment_bundle", args=[anchor.pk]), title, json.dumps(urls),
        )
        if label in LEGACY_UPLOAD_MODELS:
            links.append(buttons)
        else:
            individual = format_html_join(" ", '<li><a href="{}">{}</a></li>', downloads)
            links.append(format_html(
                '{}<details><summary>فهرست فایل‌ها ({})</summary><ul>{}</ul></details>',
                buttons, len(downloads), individual,
            ))
    return format_html_join(" ", "{}", ((link,) for link in links))
