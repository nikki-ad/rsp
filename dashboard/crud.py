from core.upload_progress import render_upload_form, upload_success
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from academic.models import AcademicYear, Classroom, Enrollment, Grade, TeacherClassAssignment
from accounts.choices import Role
from accounts.forms import (
    StudentCreateForm,
    StudentEditForm,
    TeacherCreateForm,
    TeacherEditForm,
)
from accounts.models import StudentProfile, TeacherProfile
from accounts.permissions import is_operator, manager_required, supervisor_required
from activitylog.models import ActivityLog
from activitylog.utils import log_activity
from notifications import constants as notification_constants
from notifications.models import Announcement
from notifications.services import create_notification
from online_classes.models import BBBConfiguration, OnlineClass
from reports.models import ReportCardPeriod, StudentReportCard
from cafeteria.models import CafeteriaWeek

from .content_views import visible_classrooms
from .forms import (
    AcademicYearForm,
    AnnouncementForm,
    BBBConfigurationForm,
    ClassroomForm,
    EnrollmentManageForm,
    GradeForm,
    OnlineClassForm,
    online_class_people,
    ReportCardForm,
    ReportCardPeriodForm,
    CafeteriaMenuFormSet,
    CafeteriaPaymentCardFormSet,
    CafeteriaWeekForm,
)


@manager_required
def cafeteria_week_list(request):
    weeks = CafeteriaWeek.objects.prefetch_related("menus", "payment_cards").order_by("-start_date")
    return render(request, "dashboard/cafeteria_week_list.html", {"weeks": weeks})


@manager_required
def cafeteria_week_form(request, week_id=None):
    week = get_object_or_404(CafeteriaWeek, id=week_id) if week_id else CafeteriaWeek()
    menu_initial = None if week.pk else [
        {"day": day, "price": 0}
        for day in ["saturday", "sunday", "monday", "tuesday", "wednesday"]
    ]

    menu_formset_kwargs = {
        "instance": week,
        "prefix": "menus",
        "initial": menu_initial,
    }
    if week.pk:
        menu_formset_kwargs["queryset"] = week.menus.all().weekday_order()

    card_formset_kwargs = {
        "instance": week,
        "prefix": "payment_cards",
    }

    if request.method == "POST":
        form = CafeteriaWeekForm(request.POST, instance=week)
        formset = CafeteriaMenuFormSet(
            request.POST,
            **menu_formset_kwargs,
        )
        card_formset = CafeteriaPaymentCardFormSet(
            request.POST,
            **card_formset_kwargs,
        )
        if form.is_valid() and formset.is_valid() and card_formset.is_valid():
            with transaction.atomic():
                week = form.save()
                formset.instance = week
                card_formset.instance = week
                formset.save()
                card_formset.save()
            log_activity(
                request,
                action="cafeteria_week_updated" if week_id else "cafeteria_week_created",
                description=f"منوی غذایی {week.title} ذخیره شد.",
            )
            messages.success(request, "منوی هفتگی غذا و اطلاعات واریز ذخیره شد.")
            return redirect("cafeteria_week_list")
    else:
        form = CafeteriaWeekForm(instance=week)
        formset = CafeteriaMenuFormSet(**menu_formset_kwargs)
        card_formset = CafeteriaPaymentCardFormSet(**card_formset_kwargs)

    return render(request, "dashboard/cafeteria_week_form.html", {
        "form": form,
        "formset": formset,
        "card_formset": card_formset,
        "week": week if week.pk else None,
    })


@manager_required
def cafeteria_week_delete(request, week_id):
    week = get_object_or_404(CafeteriaWeek, id=week_id)
    if request.method == "POST":
        if week.reservations.exists():
            messages.error(request, "این هفته رزرو دارد و قابل حذف نیست؛ آن را غیرفعال کنید.")
            return redirect("cafeteria_week_list")
        label = str(week)
        week.delete()
        log_activity(request, action="cafeteria_week_deleted", description=f"منوی غذایی {label} حذف شد.")
        messages.success(request, "منوی غذایی حذف شد.")
        return redirect("cafeteria_week_list")
    return render(request, "dashboard/confirm_delete.html", {
        "object_label": str(week),
        "back_url": reverse("cafeteria_week_list"),
    })


def _save_created_by(form, request):
    obj = form.save(commit=False)
    if not obj.pk:
        obj.created_by = request.user
    obj.save()
    if hasattr(form, "save_m2m"):
        form.save_m2m()
    return obj


def _form_page(request, *, form, title, subtitle="", back_url="", wide=False, extra=None):
    context = {
        "form": form,
        "page_title": title,
        "page_subtitle": subtitle,
        "back_url": back_url,
        "wide": wide,
    }
    if extra:
        context.update(extra)
    return render(request, "dashboard/form.html", context)


@manager_required
def student_list(request):
    query = (request.GET.get("q") or "").strip()
    students = StudentProfile.objects.select_related("user").order_by(
        "user__last_name",
        "user__first_name",
    )
    if query:
        students = students.filter(
            Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
            | Q(national_code__icontains=query)
            | Q(guardian_name__icontains=query)
        )

    active_year = AcademicYear.objects.filter(status=AcademicYear.Status.ACTIVE).first()
    enrollments = {}
    if active_year:
        for enrollment in Enrollment.objects.filter(
            academic_year=active_year,
            is_active=True,
        ).select_related("classroom", "classroom__grade", "student"):
            enrollments[enrollment.student_id] = enrollment

    student_rows = []
    for student in students:
        student_rows.append(
            {
                "student": student,
                "enrollment": enrollments.get(student.id),
            }
        )

    return render(
        request,
        "dashboard/student_list.html",
        {
            "student_rows": student_rows,
            "query": query,
            "active_year": active_year,
        },
    )


@manager_required
def create_student(request):
    if request.method == "POST":
        form = StudentCreateForm(request.POST)
        if form.is_valid():
            user = form.save(created_by=request.user)
            log_activity(
                request,
                action="student_created",
                description=f"دانش‌آموز {user.get_full_name()} ثبت شد.",
            )
            messages.success(
                request,
                f"دانش‌آموز {user.get_full_name()} ثبت شد. نام کاربری: {user.username}",
            )
            return redirect("student_list")
    else:
        form = StudentCreateForm()

    return _form_page(
        request,
        form=form,
        title="ثبت دانش‌آموز",
        subtitle="دانش‌آموز در سال تحصیلی فعال ثبت‌نام می‌شود.",
        back_url=reverse("student_list"),
    )


@manager_required
def edit_student(request, student_id):
    student = get_object_or_404(
        StudentProfile.objects.select_related("user"),
        id=student_id,
    )
    active_year = AcademicYear.objects.filter(status=AcademicYear.Status.ACTIVE).first()
    enrollment = None
    if active_year:
        enrollment = Enrollment.objects.filter(
            student=student,
            academic_year=active_year,
        ).select_related("classroom").first()

    initial = {
        "username": student.user.username,
        "first_name": student.user.first_name,
        "last_name": student.user.last_name,
        "is_active": student.user.is_active,
        "national_code": student.national_code or "",
        "birth_date": student.birth_date,
        "guardian_name": student.guardian_name,
        "guardian_phone": student.guardian_phone,
        "address": student.address,
        "classroom": enrollment.classroom if enrollment and enrollment.is_active else None,
    }

    if request.method == "POST":
        form = StudentEditForm(request.POST, student=student)
        if form.is_valid():
            form.save()
            log_activity(
                request,
                action="student_updated",
                description=f"اطلاعات دانش‌آموز {student.user.get_full_name()} ویرایش شد.",
            )
            messages.success(request, "اطلاعات دانش‌آموز ذخیره شد.")
            return redirect("student_list")
    else:
        form = StudentEditForm(student=student, initial=initial)

    return _form_page(
        request,
        form=form,
        title=f"ویرایش {student.user.get_full_name() or student.user.username}",
        subtitle=f"نام کاربری: {student.user.username}",
        back_url=reverse("student_list"),
    )


@manager_required
def teacher_list(request):
    query = (request.GET.get("q") or "").strip()
    teachers = TeacherProfile.objects.select_related("user").order_by(
        "user__last_name",
        "user__first_name",
    )
    if query:
        teachers = teachers.filter(
            Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
            | Q(personnel_code__icontains=query)
            | Q(expertise__icontains=query)
        )
    return render(
        request,
        "dashboard/teacher_list.html",
        {"teachers": teachers, "query": query},
    )


@manager_required
def create_teacher(request):
    if request.method == "POST":
        form = TeacherCreateForm(request.POST)
        if form.is_valid():
            user = form.save(created_by=request.user)
            log_activity(
                request,
                action="teacher_created",
                description=f"معلم {user.get_full_name()} ثبت شد.",
            )
            messages.success(
                request,
                f"معلم {user.get_full_name()} ثبت شد. نام کاربری: {user.username}",
            )
            return redirect("teacher_list")
    else:
        form = TeacherCreateForm()

    return _form_page(
        request,
        form=form,
        title="ثبت معلم",
        subtitle="حساب معلم ساخته می‌شود و می‌تواند به کلاس‌ها اختصاص داده شود.",
        back_url=reverse("teacher_list"),
        wide=True,
    )


@manager_required
def edit_teacher(request, teacher_id):
    teacher = get_object_or_404(
        TeacherProfile.objects.select_related("user"),
        id=teacher_id,
    )
    active_year = AcademicYear.objects.filter(status=AcademicYear.Status.ACTIVE).first()
    assigned = TeacherClassAssignment.objects.filter(teacher=teacher)
    if active_year:
        assigned = assigned.filter(classroom__academic_year=active_year)

    initial = {
        "username": teacher.user.username,
        "first_name": teacher.user.first_name,
        "last_name": teacher.user.last_name,
        "is_active": teacher.user.is_active,
        "is_language_teacher": teacher.is_language_teacher,
        "personnel_code": teacher.personnel_code or "",
        "expertise": teacher.expertise or "",
        "description": teacher.description or "",
        "classrooms": [item.classroom_id for item in assigned],
    }

    if request.method == "POST":
        form = TeacherEditForm(request.POST, teacher=teacher)
        if form.is_valid():
            form.save()
            log_activity(
                request,
                action="teacher_updated",
                description=f"اطلاعات معلم {teacher.user.get_full_name()} ویرایش شد.",
            )
            messages.success(request, "اطلاعات معلم ذخیره شد.")
            return redirect("teacher_list")
    else:
        form = TeacherEditForm(teacher=teacher, initial=initial)

    return _form_page(
        request,
        form=form,
        title=f"ویرایش {teacher.user.get_full_name() or teacher.user.username}",
        subtitle=f"نام کاربری: {teacher.user.username}",
        back_url=reverse("teacher_list"),
        wide=True,
    )


@manager_required
def academic_year_list(request):
    years = AcademicYear.objects.annotate(
        classroom_count=Count("classrooms", distinct=True),
        enrollment_count=Count("enrollments", distinct=True),
    )
    return render(request, "dashboard/academic_year_list.html", {"years": years})


@manager_required
def academic_year_form(request, year_id=None):
    instance = get_object_or_404(AcademicYear, id=year_id) if year_id else None
    if request.method == "POST":
        form = AcademicYearForm(request.POST, instance=instance)
        if form.is_valid():
            year = _save_created_by(form, request)
            log_activity(
                request,
                action="academic_year_saved",
                description=f"سال تحصیلی {year.title} ذخیره شد.",
            )
            messages.success(request, "سال تحصیلی ذخیره شد.")
            return redirect("academic_year_list")
    else:
        form = AcademicYearForm(instance=instance)

    return _form_page(
        request,
        form=form,
        title="ویرایش سال تحصیلی" if instance else "سال تحصیلی جدید",
        back_url=reverse("academic_year_list"),
    )


@manager_required
def academic_year_delete(request, year_id):
    year = get_object_or_404(AcademicYear, id=year_id)
    if request.method == "POST":
        title = year.title
        year.delete()
        log_activity(request, action="academic_year_deleted", description=f"سال تحصیلی {title} حذف شد.")
        messages.success(request, "سال تحصیلی حذف شد.")
        return redirect("academic_year_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {
            "object_label": f"سال تحصیلی {year.title}",
            "back_url": reverse("academic_year_list"),
        },
    )


@manager_required
def grade_list(request):
    grades = Grade.objects.annotate(classroom_count=Count("classrooms"))
    return render(request, "dashboard/grade_list.html", {"grades": grades})


@manager_required
def grade_form(request, grade_id=None):
    instance = get_object_or_404(Grade, id=grade_id) if grade_id else None
    if request.method == "POST":
        form = GradeForm(request.POST, instance=instance)
        if form.is_valid():
            grade = _save_created_by(form, request)
            log_activity(request, action="grade_saved", description=f"پایه {grade.title} ذخیره شد.")
            messages.success(request, "پایه تحصیلی ذخیره شد.")
            return redirect("grade_list")
    else:
        form = GradeForm(instance=instance)
    return _form_page(
        request,
        form=form,
        title="ویرایش پایه" if instance else "پایه جدید",
        back_url=reverse("grade_list"),
    )


@manager_required
def grade_delete(request, grade_id):
    grade = get_object_or_404(Grade, id=grade_id)
    if request.method == "POST":
        title = grade.title
        grade.delete()
        log_activity(request, action="grade_deleted", description=f"پایه {title} حذف شد.")
        messages.success(request, "پایه تحصیلی حذف شد.")
        return redirect("grade_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": f"پایه {grade.title}", "back_url": reverse("grade_list")},
    )


@supervisor_required
def classroom_list(request):
    if is_operator(request.user):
        return render(request, "dashboard/operator_classrooms.html", {
            "classrooms": visible_classrooms(request.user),
        })
    classrooms = Classroom.objects.select_related(
        "academic_year", "grade", "daily_report_responsible__user"
    ).annotate(
        student_count=Count(
            "enrollments",
            filter=Q(enrollments__is_active=True),
            distinct=True,
        ),
        teacher_count=Count("teacher_assignments", distinct=True),
    )
    return render(request, "dashboard/classroom_list.html", {"classrooms": classrooms})


@manager_required
def classroom_form(request, classroom_id=None):
    instance = get_object_or_404(Classroom, id=classroom_id) if classroom_id else None
    if request.method == "POST":
        form = ClassroomForm(request.POST, instance=instance)
        if form.is_valid():
            classroom = form.save(commit=False)
            if not classroom.pk:
                classroom.created_by = request.user
            classroom.save()
            selected_teachers = form.cleaned_data.get("teachers") or []
            TeacherClassAssignment.objects.filter(classroom=classroom).exclude(
                teacher__in=selected_teachers,
            ).delete()
            for teacher in selected_teachers:
                TeacherClassAssignment.objects.get_or_create(
                    teacher=teacher,
                    classroom=classroom,
                    defaults={"created_by": request.user},
                )
            log_activity(
                request,
                action="classroom_saved",
                description=f"کلاس {classroom} ذخیره شد.",
            )
            messages.success(request, "کلاس ذخیره شد.")
            return redirect("classroom_list")
    else:
        initial = {}
        form = ClassroomForm(instance=instance, initial=initial)
        if instance:
            form.fields["teachers"].initial = list(
                instance.teacher_assignments.values_list("teacher_id", flat=True)
            )

    return _form_page(
        request,
        form=form,
        title="ویرایش کلاس" if instance else "کلاس جدید",
        back_url=reverse("classroom_list"),
        wide=True,
    )


@manager_required
def classroom_delete(request, classroom_id):
    classroom = get_object_or_404(Classroom, id=classroom_id)
    if request.method == "POST":
        label = str(classroom)
        classroom.delete()
        log_activity(request, action="classroom_deleted", description=f"کلاس {label} حذف شد.")
        messages.success(request, "کلاس حذف شد.")
        return redirect("classroom_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": str(classroom), "back_url": reverse("classroom_list")},
    )


@manager_required
def enrollment_list(request):
    enrollments = Enrollment.objects.select_related(
        "student__user",
        "academic_year",
        "classroom",
        "classroom__grade",
    ).order_by("-academic_year__title", "classroom__grade__order", "student__user__last_name")
    query = (request.GET.get("q") or "").strip()
    if query:
        enrollments = enrollments.filter(
            Q(student__user__first_name__icontains=query)
            | Q(student__user__last_name__icontains=query)
            | Q(classroom__name__icontains=query)
        )
    return render(
        request,
        "dashboard/enrollment_list.html",
        {"enrollments": enrollments, "query": query},
    )


@manager_required
def enrollment_form(request, enrollment_id=None):
    instance = get_object_or_404(Enrollment, id=enrollment_id) if enrollment_id else None
    if request.method == "POST":
        form = EnrollmentManageForm(request.POST, instance=instance)
        if form.is_valid():
            enrollment = _save_created_by(form, request)
            log_activity(
                request,
                action="enrollment_saved",
                description=f"ثبت‌نام {enrollment} ذخیره شد.",
            )
            messages.success(request, "ثبت‌نام ذخیره شد.")
            return redirect("enrollment_list")
    else:
        form = EnrollmentManageForm(instance=instance)
    return _form_page(
        request,
        form=form,
        title="ویرایش ثبت‌نام" if instance else "ثبت‌نام جدید",
        back_url=reverse("enrollment_list"),
    )


@manager_required
def enrollment_delete(request, enrollment_id):
    enrollment = get_object_or_404(Enrollment, id=enrollment_id)
    if request.method == "POST":
        label = str(enrollment)
        enrollment.delete()
        log_activity(request, action="enrollment_deleted", description=f"ثبت‌نام {label} حذف شد.")
        messages.success(request, "ثبت‌نام حذف شد.")
        return redirect("enrollment_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": str(enrollment), "back_url": reverse("enrollment_list")},
    )


@manager_required
def announcement_list(request):
    announcements = Announcement.objects.select_related("classroom", "classroom__grade").prefetch_related("classrooms__grade", "teachers__user")
    return render(
        request,
        "dashboard/announcement_list.html",
        {"announcements": announcements},
    )


def _notify_announcement(announcement):
    from notifications.announcements import sync_announcement
    sync_announcement(announcement)


@supervisor_required
def announcement_form(request, announcement_id=None):
    operator = request.user if is_operator(request.user) else None
    if operator and announcement_id:
        return HttpResponseForbidden()
    instance = get_object_or_404(Announcement, id=announcement_id) if announcement_id else None
    is_new = instance is None
    back_route = "admin_dashboard" if operator else "announcement_list"
    if request.method == "POST":
        form = AnnouncementForm(request.POST, request.FILES, instance=instance, operator=operator)
        if form.is_valid():
            announcement = form.save(commit=False)
            announcement.full_clean()
            if is_new:
                announcement.created_by = request.user
            announcement.save()
            form.save_attachments(announcement)
            form.save_m2m()
            log_activity(
                request,
                action="announcement_saved",
                description=f"اطلاعیه «{announcement.title}» ذخیره شد.",
            )
            _notify_announcement(announcement)
            return upload_success(request, back_route)
    else:
        form = AnnouncementForm(instance=instance, operator=operator)
    return render_upload_form(request, "dashboard/form.html", {
        "form": form,
        "page_title": "ویرایش اطلاعیه" if instance else "اطلاعیه جدید",
        "back_url": reverse(back_route),
    })


@manager_required
def announcement_delete(request, announcement_id):
    announcement = get_object_or_404(Announcement, id=announcement_id)
    if request.method == "POST":
        title = announcement.title
        announcement.notifications.all().delete()
        announcement.delete()
        log_activity(request, action="announcement_deleted", description=f"اطلاعیه «{title}» حذف شد.")
        messages.success(request, "اطلاعیه حذف شد.")
        return redirect("announcement_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": announcement.title, "back_url": reverse("announcement_list")},
    )


@manager_required
def report_card_list(request):
    periods = ReportCardPeriod.objects.select_related("academic_year").annotate(total=Count("report_cards"))
    return render(request, "dashboard/report_card_list.html", {"periods": periods})


@manager_required
def report_card_period_form(request, period_id=None):
    period = get_object_or_404(ReportCardPeriod, pk=period_id) if period_id else None
    form = ReportCardPeriodForm(request.POST or None, instance=period)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if period is None:
            obj.created_by = request.user
        obj.save()
        log_activity(request, action="report_card_period_saved", description=f"عنوان کارنامه «{obj.title}» ذخیره شد.")
        return redirect("report_card_list")
    return _form_page(request, form=form, title="ویرایش عنوان کارنامه" if period else "ساخت عنوان کارنامه", back_url=reverse("report_card_list"))


@manager_required
def report_card_period_detail(request, period_id, classroom_id=None):
    period = get_object_or_404(ReportCardPeriod, pk=period_id)
    enrollments = Enrollment.objects.filter(academic_year_id=period.academic_year_id, is_active=True)
    classroom = None
    if classroom_id:
        classroom = get_object_or_404(Classroom, pk=classroom_id, academic_year_id=period.academic_year_id)
        students = StudentProfile.objects.filter(pk__in=enrollments.filter(classroom=classroom).values("student_id"))
    elif request.GET.get("unassigned") == "1":
        students = StudentProfile.objects.filter(report_cards__period=period).exclude(pk__in=enrollments.values("student_id")).distinct()
    else:
        classrooms = Classroom.objects.filter(academic_year_id=period.academic_year_id).select_related("grade")
        return render(request, "dashboard/report_card_classes.html", {"period": period, "classrooms": classrooms})
    cards = StudentReportCard.objects.filter(period=period).select_related("student__user")
    by_student = {}
    for card in cards:
        by_student.setdefault(card.student_id, []).append(card)
    rows = [{"student": student, "cards": by_student.get(student.pk, [])} for student in students.select_related("user").order_by("user__last_name", "user__first_name")]
    return render(request, "dashboard/report_card_students.html", {"period": period, "classroom": classroom, "rows": rows})


@manager_required
def report_card_form(request, report_card_id=None):
    instance = get_object_or_404(StudentReportCard, id=report_card_id) if report_card_id else None
    if request.method == "POST":
        form = ReportCardForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            report_card = form.save(commit=False)
            if instance is None:
                report_card.created_by = request.user
            report_card.save()
            form.save_attachments(report_card)
            log_activity(
                request,
                action="report_card_saved",
                description=f"کارنامه «{report_card.title}» برای {report_card.student} ذخیره شد.",
            )
            messages.success(request, "کارنامه ذخیره شد.")
            return redirect(reverse("report_card_create") + "?period=" + str(report_card.period_id))
    else:
        form = ReportCardForm(instance=instance, initial=({"period": request.GET.get("period"), "student": request.GET.get("student")} if instance is None else None))
    return _form_page(
        request,
        form=form,
        title="ویرایش کارنامه" if instance else "ثبت کارنامه",
        back_url=reverse("report_card_list"),
    )


@manager_required
def report_card_delete(request, report_card_id):
    report_card = get_object_or_404(StudentReportCard, id=report_card_id)
    if request.method == "POST":
        title = report_card.title
        report_card.delete()
        log_activity(request, action="report_card_deleted", description=f"کارنامه «{title}» حذف شد.")
        messages.success(request, "کارنامه حذف شد.")
        return redirect("report_card_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": str(report_card), "back_url": reverse("report_card_list")},
    )


@manager_required
def online_class_manage_list(request, language=False):
    online_classes = OnlineClass.objects.filter(is_language=language).select_related(
        "academic_year",
        "bbb_configuration",
    ).annotate(
        student_count=Count("students", distinct=True),
        teacher_count=Count("teachers", distinct=True),
    )
    return render(
        request,
        "dashboard/online_class_manage_list.html",
        {"online_classes": online_classes, "language": language},
    )


@manager_required
def online_class_form(request, class_id=None, language=False):
    from .forms import LanguageOnlineClassForm
    form_class = LanguageOnlineClassForm if language else OnlineClassForm
    list_name = "language_online_manage" if language else "online_class_manage_list"
    instance = get_object_or_404(OnlineClass, id=class_id, is_language=language) if class_id else None
    if request.method == "POST":
        form = form_class(request.POST, instance=instance)
        if form.is_valid():
            online_class = form.save(commit=False)
            online_class.is_language = language
            if not online_class.pk:
                online_class.created_by = request.user
            online_class.save()
            form.save_m2m()
            log_activity(
                request,
                action="online_class_saved",
                description=f"کلاس آنلاین «{online_class.title}» ذخیره شد.",
            )
            messages.success(request, "کلاس آنلاین ذخیره شد.")
            return redirect(list_name)
    else:
        form = form_class(instance=instance)
    return _form_page(
        request,
        form=form,
        title=("ویرایش کلاس آنلاین" if instance else "کلاس آنلاین جدید") + (" واحد زبان" if language else ""),
        back_url=reverse(list_name),
        wide=True,
        extra={"year_people_endpoint": reverse("language_online_people") if language else reverse("load_year_people")},
    )


@manager_required
def online_class_delete(request, class_id, language=False):
    list_name = "language_online_manage" if language else "online_class_manage_list"
    online_class = get_object_or_404(OnlineClass, id=class_id, is_language=language)
    if request.method == "POST":
        title = online_class.title
        online_class.delete()
        log_activity(request, action="online_class_deleted", description=f"کلاس آنلاین «{title}» حذف شد.")
        messages.success(request, "کلاس آنلاین حذف شد.")
        return redirect(list_name)
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": online_class.title, "back_url": reverse(list_name)},
    )


@manager_required
def bbb_config_list(request):
    configs = BBBConfiguration.objects.all()
    return render(request, "dashboard/bbb_config_list.html", {"configs": configs})


@manager_required
def bbb_config_test(request, config_id):
    from online_classes.services import test_bbb_connection
    import requests
    if request.method != "POST":
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["POST"])
    config = get_object_or_404(BBBConfiguration, id=config_id)
    try:
        test_bbb_connection(config)
    except (requests.RequestException, ValueError):
        messages.error(request, "تست ناموفق: آدرس API، کلید محرمانه و دسترسی شبکه سرور را بررسی کنید.")
    else:
        messages.success(request, "اتصال به BBB موفق است؛ آدرس API و کلید محرمانه تأیید شدند.")
    return redirect("bbb_config_list")


@manager_required
def bbb_config_form(request, config_id=None):
    instance = get_object_or_404(BBBConfiguration, id=config_id) if config_id else None
    if request.method == "POST":
        form = BBBConfigurationForm(request.POST, instance=instance)
        if form.is_valid():
            _save_created_by(form, request)
            messages.success(request, "تنظیمات BigBlueButton ذخیره شد.")
            return redirect("bbb_config_list")
    else:
        form = BBBConfigurationForm(instance=instance)
    return _form_page(
        request,
        form=form,
        title="ویرایش سرویس BBB" if instance else "سرویس BBB جدید",
        back_url=reverse("bbb_config_list"),
    )


@manager_required
def bbb_config_delete(request, config_id):
    config = get_object_or_404(BBBConfiguration, id=config_id)
    if request.method == "POST":
        config.delete()
        messages.success(request, "سرویس حذف شد.")
        return redirect("bbb_config_list")
    return render(
        request,
        "dashboard/confirm_delete.html",
        {"object_label": config.name, "back_url": reverse("bbb_config_list")},
    )


@manager_required
def activity_log_list(request):
    query = (request.GET.get("q") or "").strip()
    logs = ActivityLog.objects.select_related("user")
    if query:
        logs = logs.filter(
            Q(action__icontains=query)
            | Q(description__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
        )
    return render(
        request,
        "dashboard/activity_log_list.html",
        {"logs": logs[:400], "query": query},
    )


@login_required
def load_year_people(request):
    if not request.user.is_school_admin:
        return JsonResponse({"students": [], "teachers": []}, status=403)

    year_id = request.GET.get("academic_year")
    from uuid import UUID
    try:
        year_id = UUID(year_id) if year_id else None
    except ValueError:
        return JsonResponse({"classrooms": [], "students": [], "teachers": []}, status=400)
    students = StudentProfile.objects.select_related("user")
    if year_id:
        students = students.filter(
            enrollments__academic_year_id=year_id,
            enrollments__is_active=True,
        ).distinct()

    teachers = TeacherProfile.objects.select_related("user").order_by(
        "user__last_name",
        "user__first_name",
    )
    students = students.order_by("user__last_name", "user__first_name")

    return JsonResponse(
        {
            "classrooms": online_class_people(year_id),
            "students": [
                {"id": str(item.id), "name": str(item)}
                for item in students
            ],
            "teachers": [
                {"id": str(item.id), "name": str(item)}
                for item in teachers
            ],
        }
    )


@manager_required
def language_online_people_view(request):
    from django.http import HttpResponseForbidden, JsonResponse
    from .forms import language_online_people
    from uuid import UUID
    try:
        year = UUID(request.GET.get("academic_year", ""))
    except (ValueError, TypeError):
        return JsonResponse({"classrooms": []})
    return JsonResponse({"classrooms": language_online_people(year)})
