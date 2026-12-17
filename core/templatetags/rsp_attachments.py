from pathlib import Path
from django import template
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils.html import format_html_join

from core.attachments import ExtraAttachment

register = template.Library()


@register.simple_tag
def attachment_links(parent, field_name=""):
    if not parent or not parent.pk:
        return ""
    content_type = ContentType.objects.get_for_model(parent)
    files = ExtraAttachment.objects.filter(content_type=content_type, object_id=parent.pk)
    if field_name:
        files = files.filter(field_name=field_name)
    return format_html_join(" ", '<a class="btn btn-ghost" href="{}">{}</a>', (
        (reverse("download_extra_attachment", args=[item.pk]), Path(item.stored_name).name)
        for item in files.order_by("field_name", "position", "pk")
    ))
