from django.conf import settings
from django.db import models
from core.uploads import validate_video

from core.models import BaseModel


class Assignment(BaseModel):

    teacher = models.ForeignKey(
        "accounts.TeacherProfile",
        on_delete=models.CASCADE,
        related_name="assignments",
        verbose_name="معلم",
        null=True,
        blank=True,
    )

    manager_author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name="ثبت‌کننده مدیریتی",
        null=True,
        blank=True,
    )

    @property
    def author_label(self):
        if self.teacher_id:
            user = self.teacher.user
            return f"معلم: {user.get_full_name() or user.username}"
        return "ثبت‌کننده: مدیریت"

    classroom = models.ForeignKey(
        "academic.Classroom",
        on_delete=models.CASCADE,
        related_name="assignments",
        verbose_name="کلاس",
    )

    title = models.CharField(
        max_length=200,
        verbose_name="عنوان تکلیف",
    )

    description = models.TextField(
        blank=True,
        null=True,
        verbose_name="توضیحات",
    )

    file = models.FileField(
        upload_to="assignments/",
        blank=True,
        null=True,
        verbose_name="فایل تکلیف",
    )


    image = models.ImageField(upload_to="assignments/images/", blank=True, verbose_name="عکس تکلیف")
    video = models.FileField(upload_to="assignments/videos/", blank=True, validators=[validate_video], verbose_name="فیلم تکلیف")

    class Meta:
        verbose_name = "تکلیف"
        verbose_name_plural = "تکالیف"


    def __str__(self):
        return self.title

class AssignmentSubmission(BaseModel):
    feedback_type = models.CharField(max_length=10, default="text",
        choices=(("text", "متن"), ("file", "فایل"), ("image", "عکس"), ("video", "فیلم")),
        verbose_name="نوع پاسخ معلم")
    feedback_file = models.FileField(upload_to="teacher_feedback/", blank=True, verbose_name="پیوست پاسخ معلم")

    @property
    def has_answer(self):
        return bool((self.answer_text or "").strip() or self.file)

    @property
    def has_feedback(self):
        return bool(self.teacher_feedback or self.feedback_file)


    assignment = models.ForeignKey(
        Assignment,
        on_delete=models.CASCADE,
        related_name="submissions",
        verbose_name="تکلیف",
    )

    student = models.ForeignKey(
        "accounts.StudentProfile",
        on_delete=models.CASCADE,
        related_name="assignment_submissions",
        verbose_name="دانش‌آموز",
    )

    answer_text = models.TextField(
        blank=True,
        null=True,
        verbose_name="متن پاسخ",
    )

    file = models.FileField(
        upload_to="assignment_submissions/",
        blank=True,
        null=True,
        verbose_name="فایل پاسخ",
    )

    EVALUATION_CHOICES = (
        ("excellent", "خیلی خوب"),
        ("good", "خوب"),
        ("acceptable", "قابل قبول"),
        ("needs_effort", "نیاز به تلاش"),
    )

    evaluation = models.CharField(
        max_length=20,
        choices=EVALUATION_CHOICES,
        blank=True,
        null=True,
        verbose_name="ارزیابی توصیفی",
    )

    teacher_feedback = models.TextField(
        blank=True,
        null=True,
        verbose_name="بازخورد معلم",
    )


    class Meta:
        verbose_name = "پاسخ تکلیف"
        verbose_name_plural = "پاسخ‌های تکلیف"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "assignment",
                    "student",
                ],
                name="unique_assignment_student_submission",
            )
        ]


    def __str__(self):
        return f"{self.student} - {self.assignment}"

from .homework_models import HomeworkDeficiency  # noqa: E402,F401
