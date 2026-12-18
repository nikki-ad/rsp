from django.db import migrations, models
from core.uploads import validate_pdf_or_image


class Migration(migrations.Migration):
    dependencies = [("cafeteria", "0004_cafeteriapaymentcard")]
    operations = [
        # Preserve the same database column, nullability and stored filenames.
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="cafeteriareservation", name="receipt_image",
                    field=models.FileField(
                        upload_to="cafeteria_receipts/", blank=True, null=True,
                        validators=[validate_pdf_or_image],
                        verbose_name="فایل فیش واریزی (PDF یا عکس)",
                    ),
                )
            ],
        )
    ]
