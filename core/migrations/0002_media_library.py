from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0001_extra_attachment")]
    operations = [
        migrations.CreateModel(
            name="MediaLibrary",
            fields=[],
            options={"proxy": True, "verbose_name": "مدیریت رسانه",
                     "verbose_name_plural": "مدیریت رسانه‌ها", "indexes": [], "constraints": []},
            bases=("core.extraattachment",),
        ),
    ]
