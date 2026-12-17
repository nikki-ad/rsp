from accounts.permissions import is_operator, is_school_admin, school_teacher_only, language_teacher_redirect
from core.upload_progress import render_upload_form, upload_success
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from .models import EducationalMaterial
from .forms import EducationalMaterialCreateForm, assigned_active_classrooms
from activitylog.utils import log_activity
from django.urls import reverse

from notifications import constants as notification_constants
from notifications.services import create_notification
from django.http import HttpResponseForbidden , FileResponse
from academic.models import AcademicYear
from academic.models import Enrollment
from core.uploads import attachment_response


@login_required
def student_material_list(request):
    if not hasattr(request.user, "student_profile"):
        return HttpResponseForbidden("شما اجازه مشاهده این صفحه را ندارید.")
    enrollment = Enrollment.objects.filter(
        student=request.user.student_profile,
        is_active=True,
        academic_year__status=AcademicYear.Status.ACTIVE,
    ).select_related("classroom").first()
    materials = EducationalMaterial.objects.none()
    if enrollment:
        materials = enrollment.classroom.materials.select_related("teacher__user").order_by("-created_at")
    return render(request, "materials/student_material_list.html", {
        "materials": materials,
        "enrollment": enrollment,
    })



@login_required
@language_teacher_redirect("teacher_language_dashboard")
def create_material(request):


    if not hasattr(request.user, "teacher_profile"):
        return HttpResponseForbidden(
            "شما اجازه ایجاد مطلب آموزشی را ندارید."
        )

    teacher = request.user.teacher_profile

    if request.method == "POST":
        form = EducationalMaterialCreateForm(
            request.POST,
            request.FILES,
            teacher=teacher,
        )

        if form.is_valid():
            material = form.save(commit=False)
            material.teacher = teacher
            material.save()
            form.save_attachments(material)
            form.save_m2m()
            for classroom in material.classrooms.all():

                active_enrollments = classroom.enrollments.filter(
                    is_active=True,
                ).select_related(
                    "student__user",
                )

                for enrollment in active_enrollments:

                    create_notification(
                        recipient=enrollment.student.user,
                        notification_type=notification_constants.MATERIAL,
                        title=f"مطلب آموزشی جدید: {material.title}",
                        message=f"برای کلاس {classroom} یک مطلب آموزشی جدید منتشر شد.",
                        url=reverse("student_material_list"),
                    )

            return upload_success(request, "teacher_material_list")

    else:
        form = EducationalMaterialCreateForm(
            teacher=teacher,
        )

    return render_upload_form(
        request,
        "materials/create_material.html",
        {
            "form": form,
        },
    )


@login_required
def download_material(request, material_id):
    if is_school_admin(request.user) or is_operator(request.user):
        materials = EducationalMaterial.objects.all()
        if is_operator(request.user):
            materials = materials.filter(classrooms__supervising_operators=request.user).distinct()
        return attachment_response(get_object_or_404(materials, pk=material_id).file)

    teacher = getattr(request.user, "teacher_profile", None)
    student = getattr(request.user, "student_profile", None)
    filters = {"content_type__in": ["file", "image", "video"],
               "classrooms__academic_year__status": AcademicYear.Status.ACTIVE}
    if teacher:
        if teacher.is_language_teacher:
            return HttpResponseForbidden()
        filters["teacher"] = teacher
    elif student:
        filters.update(classrooms__enrollments__student=student,
                       classrooms__enrollments__is_active=True)
    else:
        return HttpResponseForbidden()
    material = get_object_or_404(EducationalMaterial.objects.filter(**filters).distinct(),
                                 id=material_id)

    return attachment_response(material.file)



@login_required
@school_teacher_only
def edit_material(request, material_id):
    if not hasattr(request.user, "teacher_profile"):
        return HttpResponseForbidden("شما اجازه ویرایش مطلب آموزشی را ندارید.")
    teacher = request.user.teacher_profile
    material = get_object_or_404(EducationalMaterial, id=material_id, teacher=teacher)
    if material.classrooms.exclude(pk__in=assigned_active_classrooms(teacher)).exists():
        return HttpResponseForbidden("کلاس‌های این مطلب باید فعال و متعلق به شما باشند.")
    form = EducationalMaterialCreateForm(
        request.POST if request.method == "POST" else None, request.FILES or None,
        instance=material, teacher=teacher)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request, action="material_updated", description=f"مطلب «{material.title}» ویرایش شد.")
        return upload_success(request, "teacher_material_list")
    return render_upload_form(request, "materials/create_material.html", {"form": form, "editing": True})


@login_required
@language_teacher_redirect("teacher_language_material_list")
def teacher_material_list(request):
    if not hasattr(request.user, "teacher_profile"):
        return HttpResponseForbidden("این بخش مخصوص معلم است.")
    teacher = request.user.teacher_profile
    materials = EducationalMaterial.objects.filter(
        teacher=teacher, classrooms__in=assigned_active_classrooms(teacher)
    ).select_related("teacher__user").prefetch_related("classrooms").distinct().order_by("-created_at")
    return render(request, "materials/teacher_material_list.html", {"materials": materials})
