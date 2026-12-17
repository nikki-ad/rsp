from .attachments import MultipleUploadsMixin


class MultipleUploadsAdminMixin:
    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if issubclass(form, MultipleUploadsMixin):
            return form
        return type("MultipleUploadsAdminForm", (MultipleUploadsMixin, form), {})

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.save_attachments(form.instance)
