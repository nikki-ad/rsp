from django import template
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils.html import format_html_join

from core.attachments import ExtraAttachment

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
    "notifications.announcement": {"image": "دریافت تصاویر اطلاعیه"},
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
    seen = set()
    links = []
    for item in files.order_by("field_name", "position", "pk"):
        if item.field_name in seen:
            continue
        seen.add(item.field_name)
        links.append((reverse("download_attachment_bundle", args=[item.pk]),
                      labels.get(item.field_name, "دریافت همه پیوست‌ها")))
    return format_html_join(" ", '<a class="btn btn-ghost" href="{}">{} (ZIP)</a>', links)
