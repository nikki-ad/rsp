from core.jalali_admin import JalaliAdminMixin
from django.contrib import admin


class BaseAdmin(JalaliAdminMixin, admin.ModelAdmin):
    readonly_fields = (
        "id",
        "created_at",
        "updated_at",
        "created_by",
    )

    def save_model(self, request, obj, form, change):
        if not obj.created_by:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

from . import media_admin  # noqa: E402,F401
