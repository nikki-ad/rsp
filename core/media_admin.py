from pathlib import Path
import mimetypes
import os

from django.contrib import admin, messages
from django.db import transaction
import logging
from django.core import signing
from django.core.exceptions import SuspiciousFileOperation, PermissionDenied
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.views.decorators.http import require_GET, require_http_methods

from activitylog.utils import log_activity
from .models import MediaLibrary
from .media_library import inventory, references, open_parent, detach_references

logger = logging.getLogger(__name__)


@admin.register(MediaLibrary)
class MediaLibraryAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_urls(self):
        return [
            path("file/<str:token>/", self.admin_site.admin_view(require_GET(self.file_view)),
                 name="core_medialibrary_file"),
            path("delete/<str:token>/", self.admin_site.admin_view(require_http_methods(["GET", "POST"])(self.media_delete)),
                 name="core_medialibrary_delete_file"),
            path("bulk-delete/", self.admin_site.admin_view(require_http_methods(["POST"])(self.bulk_delete)),
                 name="core_medialibrary_bulk_delete"),
        ] + super().get_urls()

    def context(self, request, **kwargs):
        return {**self.admin_site.each_context(request), "opts": self.model._meta,
                "title": "مدیریت رسانه‌ها", **kwargs}

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        query = request.GET.get("q", "").strip()
        scope = request.GET.get("scope", "all")
        root = request.GET.get("root", "all")
        error = ""
        rows, total, count = [], 0, 0
        try:
            refs = references()
            for item in inventory(refs):
                total += item["size"]
                count += 1
                if root != "all" and item["root"] != root:
                    continue
                if query and query.casefold() not in item["name"].casefold():
                    continue
                if scope == "unused" and item["references"]:
                    continue
                if scope == "used" and not item["references"]:
                    continue
                rows.append(item)
        except (OSError, NotImplementedError, ValueError, SuspiciousFileOperation, AttributeError):
            error = "بررسی کامل فایل‌ها ممکن نشد. حذف غیرفعال است؛ با مسئول سرور تماس بگیرید."
            rows = []
        rows.sort(key=lambda row: row["size"], reverse=True)
        page = Paginator(rows, 50).get_page(request.GET.get("page"))
        return TemplateResponse(request, "admin/core/media_library.html",
            self.context(request, page=page, total=total, count=count, query=query,
                         scope=scope, root=root, error=error,
                         can_delete=not error and self.has_delete_permission(request)))

    def file_view(self, request, token):
        if not self.has_view_permission(request):
            raise PermissionDenied
        try:
            with open_parent(token) as (directory, name, _):
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
                stream = os.fdopen(fd, "rb")
        except (OSError, signing.BadSignature, SuspiciousFileOperation, ValueError):
            raise Http404
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        safe = mime in {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf",
                        "video/mp4", "video/webm", "audio/mpeg", "audio/ogg"}
        preview = request.GET.get("preview") == "1" and safe
        response = FileResponse(stream, as_attachment=not preview, filename=name,
                                content_type=mime if preview else "application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        response["Cache-Control"] = "private, no-store"
        return response

    def remove_file(self, token):
        with transaction.atomic():
            with open_parent(token) as (_, name, full):
                changed = detach_references(full)
                if full in references():
                    raise SuspiciousFileOperation("References remain")
                def unlink():
                    try:
                        with open_parent(token) as (directory, filename, path):
                            if path in references():
                                raise SuspiciousFileOperation("File was referenced again")
                            os.unlink(filename, dir_fd=directory)
                    except (OSError, ValueError, SuspiciousFileOperation, signing.BadSignature):
                        logger.exception("Could not remove media file after detaching")
                        raise
                transaction.on_commit(unlink)
        return name, changed

    def media_delete(self, request, token):
        if not self.has_view_permission(request) or not self.has_delete_permission(request):
            raise PermissionDenied
        back = reverse("admin:core_medialibrary_changelist")
        try:
            if request.method == "POST":
                if request.POST.get("confirm") != "yes":
                    raise PermissionDenied
                name, changed = self.remove_file(token)
                log_activity(request, action="media_delete_requested",
                             description=f"درخواست حذف رسانه: {name}؛ اتصال‌ها: {changed}")
                self.message_user(request, "درخواست حذف فایل و اتصال‌های آن انجام شد.", messages.SUCCESS)
                return HttpResponseRedirect(back)
            with open_parent(token) as (_, name, full):
                linked = len(references().get(full, []))
        except (OSError, signing.BadSignature, SuspiciousFileOperation, ValueError, NotImplementedError, AttributeError):
            self.message_user(request, "فایل یا فهرست منابع تغییر کرده است. حذف انجام نشد.", messages.ERROR)
            return HttpResponseRedirect(back)
        return TemplateResponse(request, "admin/core/media_confirm_delete.html",
                                self.context(request, name=name, linked=linked, back=back))

    def bulk_delete(self, request):
        if not self.has_view_permission(request) or not self.has_delete_permission(request):
            raise PermissionDenied
        back = reverse("admin:core_medialibrary_changelist")
        tokens = list(dict.fromkeys(request.POST.getlist("tokens")))
        if not tokens or len(tokens) > 200:
            self.message_user(request, "بین ۱ تا ۲۰۰ فایل انتخاب کنید.", messages.ERROR)
            return HttpResponseRedirect(back)
        if request.POST.get("confirm") != "yes":
            selected = []
            try:
                refs = references()
                for token in tokens:
                    with open_parent(token) as (_, name, full):
                        selected.append({"name": name, "linked": len(refs.get(full, []))})
            except (OSError, signing.BadSignature, SuspiciousFileOperation, ValueError, NotImplementedError, AttributeError):
                self.message_user(request, "فهرست تغییر کرده است. دوباره انتخاب کنید.", messages.ERROR)
                return HttpResponseRedirect(back)
            return TemplateResponse(request, "admin/core/media_bulk_confirm.html",
                self.context(request, selected=selected, tokens=tokens, back=back))
        done, failed = 0, 0
        for token in tokens:
            try:
                name, changed = self.remove_file(token)
                log_activity(request, action="media_delete_requested",
                             description=f"درخواست حذف رسانه: {name}؛ اتصال‌ها: {changed}")
                done += 1
            except (OSError, signing.BadSignature, SuspiciousFileOperation, ValueError, NotImplementedError, AttributeError):
                failed += 1
        self.message_user(request, f"درخواست حذف {done} فایل ثبت شد. ناموفق {failed} فایل.",
                          messages.WARNING if failed else messages.SUCCESS)
        return HttpResponseRedirect(back)
