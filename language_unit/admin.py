from django.contrib import admin
from core.attachment_admin import MultipleUploadsAdminMixin
from .models import LanguageAssignment, LanguageAssignmentSubmission, LanguageGroup, LanguageMaterial

admin.site.register(LanguageGroup)


@admin.register(LanguageMaterial)
class LanguageMaterialAdmin(MultipleUploadsAdminMixin, admin.ModelAdmin):
    pass


@admin.register(LanguageAssignment)
class LanguageAssignmentAdmin(MultipleUploadsAdminMixin, admin.ModelAdmin):
    pass


@admin.register(LanguageAssignmentSubmission)
class LanguageSubmissionAdmin(MultipleUploadsAdminMixin, admin.ModelAdmin):
    pass
