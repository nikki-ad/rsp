import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [("contenttypes", "0002_remove_content_type_name")]
    operations = [
        migrations.CreateModel(
            name="ExtraAttachment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("object_id", models.UUIDField()),
                ("field_name", models.CharField(max_length=80)),
                ("stored_name", models.CharField(max_length=500)),
                ("position", models.PositiveIntegerField(default=0)),
                ("content_type", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="contenttypes.contenttype")),
            ],
            options={"indexes": [models.Index(fields=["content_type", "object_id"], name="extra_attachment_parent")]},
        ),
    ]
