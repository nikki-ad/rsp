from django.db import migrations, models
from django.core.validators import FileExtensionValidator
from core.uploads import validate_pdf_or_image


class Migration(migrations.Migration):
    dependencies = [("notifications", "0006_announcement_notified_users")]
    operations = [
        # ImageField and FileField have the same varchar(100) database storage.
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="announcement", name="image",
                    field=models.FileField(
                        upload_to="announcements/%Y/%m/", blank=True,
                        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp", "gif", "pdf"]), validate_pdf_or_image],
                        verbose_name="پیوست اطلاعیه (اختیاری)",
                        help_text="PDF یا تصویر JPG، PNG، WebP و GIF؛ برای اطلاعیه متنی، این بخش را خالی بگذارید.",
                    ),
                )
            ],
        )
    ]
