from django.db import transaction
from core.submission_answers import save_answer, delete_answer
from django.contrib import messages
from accounts.permissions import is_operator, school_teacher_only, language_teacher_redirect, is_school_admin
from core.upload_progress import render_upload_form, upload_success
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from academic.models import AcademicYear, Classroom
from materials.forms import assigned_active_classrooms
from .models import Assignment, AssignmentSubmission
from .forms import (
    AssignmentCreateForm,
    AssignmentSubmissionForm,
    AssignmentEvaluationForm,
)
from django.urls import reverse
from activitylog.utils import log_activity
from notifications import constants as notification_constants
from notifications.services import create_notification
from django.http import FileResponse, HttpResponseForbidden, Http404
from core.uploads import attachment_response


def _teacher_or_denied(request):
    if not hasattr(request.user, "teacher_profile"):
        return None, render(request, "dashboard/access_denied.html", status=403)
    return request.user.teacher_profile, None


def _student_or_forbidden(request):
    if not hasattr(request.user, "student_profile"):
        return None, HttpResponseForbidden(
            "شما اجازه دسترسی به این صفحه را ندارید."
        )
    return request.user.student_profile, None


@login_required
def student_assignment_list(request):
    student, forbidden = _student_or_forbidden(request)
    if forbidden:
        return forbidden
    assignments = Assignment.objects.filter(
        classroom__enrollments__student=student,
        classroom__enrollments__is_active=True,
        classroom__academic_year__status=AcademicYear.Status.ACTIVE,
    ).select_related("teacher__user", "classroom").distinct().order_by("-created_at")
    submissions = {
        submission.assignment_id: submission
        for submission in student.assignment_submissions.select_related("assignment")
    }
    assignment_items = [
        {"assignment": assignment, "submission": submissions.get(assignment.id)}
        for assignment in assignments
    ]
    return render(request, "assignments/student_assignment_list.html", {
        "assignment_items": assignment_items,
    })


@login_required
@school_teacher_only
def create_assignment(request, classroom_id):
    manager_view = is_school_admin(request.user)
    teacher = None
    classrooms = Classroom.objects.filter(academic_year__status=AcademicYear.Status.ACTIVE)
    if not manager_view:
        teacher, denied = _teacher_or_denied(request)
        if denied:
            return denied
        classrooms = classrooms.filter(teacher_assignments__teacher=teacher)
    classroom = get_object_or_404(classrooms, pk=classroom_id)
    back_route = "manager_class_assignments" if manager_view else "teacher_class_detail"

    if request.method == "POST":

        form = AssignmentCreateForm(
            request.POST,
            request.FILES,
        )

        if form.is_valid():

            assignment = form.save(commit=False)

            assignment.teacher = teacher
            if manager_view:
                assignment.manager_author = request.user
            assignment.classroom = classroom

            assignment.save()
            form.save_attachments(assignment)

            log_activity(
                request,
                action="assignment_created",
                description=(
                    f"تکلیف «{assignment.title}» "
                    f"برای کلاس {classroom} ایجاد شد."
                ),
            )

            active_enrollments = classroom.enrollments.filter(
                is_active=True,
            ).select_related(
                "student__user",
            )

            for enrollment in active_enrollments:
                create_notification(
                    recipient=enrollment.student.user,
                    notification_type=notification_constants.ASSIGNMENT,
                    title=f"تکلیف جدید: {assignment.title}",
                    message=f"یک تکلیف جدید برای کلاس {classroom} ثبت شده است.",
                    url=reverse("student_assignment_list"),
                )

            return upload_success(
                request,
                back_route,
                classroom_id=classroom.id,
            )

    else:

        form = AssignmentCreateForm()

    return render_upload_form(
        request,
        "assignments/create_assignment.html",
        {
            "form": form,
            "classroom": classroom,
            "back_route": back_route,
        }
    )

@login_required
@transaction.atomic
def submit_assignment(request, assignment_id):
    student, forbidden = _student_or_forbidden(request)
    if forbidden:
        return forbidden


    assignment = get_object_or_404(
        Assignment,
        id=assignment_id,
        classroom__academic_year__status=AcademicYear.Status.ACTIVE,
        classroom__enrollments__student=student,
        classroom__enrollments__academic_year__status=AcademicYear.Status.ACTIVE,
        classroom__enrollments__is_active=True,
    )


    if request.method == "POST":
        type(student).objects.select_for_update().get(pk=student.pk)
    submission = AssignmentSubmission.objects.select_for_update().filter(
        assignment=assignment,
        student=student,
    ).first()


    if request.method == "POST":
        if request.POST.get("action") == "delete_response":
            delete_answer(submission)
            log_activity(request, action="assignment_submission_deleted",
                         description=f"پاسخ تکلیف «{assignment.title}» حذف شد.")
            messages.success(request, "پاسخ قبلی حذف شد. اکنون می‌توانید پاسخ جدید ارسال کنید.")
            return redirect("submit_assignment", assignment_id=assignment.pk)
        old_name = submission.file.name if submission else None

        form = AssignmentSubmissionForm(
            request.POST,
            request.FILES,
            instance=submission,
        )

        if form.is_valid():

            submission = save_answer(form, submission, old_name, assignment, student, request.user)

            log_activity(
                request,
                action="assignment_submission",
                description=(
                    f"پاسخ تکلیف «{assignment.title}» "
                    f"توسط {student.user.get_full_name()} ثبت یا ویرایش شد."
                ),
            )

            author = assignment.teacher.user if assignment.teacher_id else assignment.manager_author
            if author is not None:
                create_notification(
                    recipient=author,
                    notification_type=notification_constants.ASSIGNMENT,
                    title="پاسخ جدید برای تکلیف",
                    message=f"{student.user.get_full_name()} پاسخ تکلیف «{assignment.title}» را ارسال کرد.",
                    url=reverse(
                        "assignment_submissions",
                        args=[assignment.id],
                    ),
                )

            return redirect(
                "student_dashboard"
            )

    else:

        form = AssignmentSubmissionForm(
            instance=submission
        )


    if request.method == "POST" and submission is not None:
        submission.refresh_from_db()

    return render(
        request,
        "assignments/submit_assignment.html",
        {
            "assignment": assignment,
            "form": form,
            "submission": submission,
        }
    )


@login_required
@school_teacher_only
def assignment_submissions(request, assignment_id):
    manager_view = is_school_admin(request.user)
    filters = {}
    if not manager_view:
        teacher, denied = _teacher_or_denied(request)
        if denied:
            return denied
        filters = {"teacher": teacher, "classroom__academic_year__status": AcademicYear.Status.ACTIVE}
    assignment = get_object_or_404(Assignment, id=assignment_id, **filters)

    submissions = assignment.submissions.all()

    return render(
        request,
        "assignments/submissions.html",
        {
            "assignment": assignment,
            "submissions": submissions.select_related("student__user"),
            "manager_view": manager_view,
        }
    )


@login_required
@school_teacher_only
def evaluate_submission(request, submission_id):
    teacher, denied = _teacher_or_denied(request)
    if denied:
        return denied


    submission = get_object_or_404(
        AssignmentSubmission,
        id=submission_id,
        assignment__teacher=teacher,
        assignment__classroom__academic_year__status=AcademicYear.Status.ACTIVE,
    )

    if request.method == "POST":

        form = AssignmentEvaluationForm(
            request.POST,
            request.FILES,
            instance=submission,
        )

        if form.is_valid():

            form.save()

            log_activity(
                request,
                action="assignment_evaluation",
                description=(
                    f"تکلیف «{submission.assignment.title}» "
                    f"برای {submission.student.user.get_full_name()} "
                    f"توسط معلم ارزیابی شد."
                ),
            )

            student_user = submission.student.user
            create_notification(
                recipient=student_user,
                notification_type=notification_constants.ASSIGNMENT,
                title="پاسخ معلم برای تکلیف شما",
                message=(
                    f"معلم برای پاسخ تکلیف «{submission.assignment.title}» بازخورد ثبت کرد."
                ),
                url=reverse("student_assignment_list"),
            )

            return upload_success(
                request, "assignment_submissions",
                assignment_id=submission.assignment.id,
            )

    else:

        form = AssignmentEvaluationForm(
            instance=submission,
        )

    return render_upload_form(
        request,
        "assignments/evaluate_submission.html",
        {
            "submission": submission,
            "form": form,
        },
    )

@login_required
@school_teacher_only
def delete_assignment(request, assignment_id):
    teacher, denied = _teacher_or_denied(request)
    if denied:
        return denied


    assignment = get_object_or_404(
        Assignment,
        id=assignment_id,
        teacher=teacher,
        classroom__academic_year__status=AcademicYear.Status.ACTIVE,
    )

    if request.method == "POST":
        classroom_id = assignment.classroom.id
        assignment_title = assignment.title

        assignment.delete()

        log_activity(
            request,
            action="assignment_deleted",
            description=(
                f"تکلیف «{assignment_title}» "
                f"توسط معلم حذف شد."
            ),
        )

        return redirect(
            "teacher_class_detail",
            classroom_id=classroom_id,
        )

    return render(
        request,
        "assignments/delete_assignment.html",
        {
            "assignment": assignment,
        },
    )

@login_required
def download_assignment_file(request, assignment_id, attachment="file"):
    if attachment not in {"file", "image", "video"}:
        raise Http404()
    if is_school_admin(request.user) or is_operator(request.user):
        assignments = Assignment.objects.all()
        if is_operator(request.user):
            assignments = assignments.filter(classroom__supervising_operators=request.user)
        return attachment_response(getattr(get_object_or_404(assignments, pk=assignment_id), attachment))

    filters = {"classroom__academic_year__status": AcademicYear.Status.ACTIVE}
    teacher = getattr(request.user, "teacher_profile", None)
    student = getattr(request.user, "student_profile", None)
    if teacher:
        if teacher.is_language_teacher:
            return HttpResponseForbidden()
        filters["teacher"] = teacher
    elif student:
        filters.update(classroom__enrollments__student=student,
                       classroom__enrollments__is_active=True)
    else:
        return HttpResponseForbidden()
    assignment = get_object_or_404(Assignment.objects.filter(**filters).distinct(),
                                   id=assignment_id)

    return attachment_response(getattr(assignment, attachment))



@login_required
@school_teacher_only
def download_submission_file(request, submission_id):

    filters = {}
    if not is_school_admin(request.user):
        teacher, denied = _teacher_or_denied(request)
        if denied:
            return denied
        filters = {"assignment__teacher": teacher,
                   "assignment__classroom__academic_year__status": AcademicYear.Status.ACTIVE}
    submission = get_object_or_404(AssignmentSubmission, id=submission_id, **filters)
    return attachment_response(submission.file)


@login_required
@language_teacher_redirect("teacher_language_assignment_list")
def teacher_assignment_list(request):
    teacher, denied = _teacher_or_denied(request)
    if denied:
        return denied
    return render(request, "assignments/teacher_assignment_list.html", {
        "classrooms": assigned_active_classrooms(teacher),
        "assignments": Assignment.objects.filter(teacher=teacher,
            classroom__academic_year__status=AcademicYear.Status.ACTIVE
        ).select_related("classroom").order_by("-created_at"),
    })


@login_required
@school_teacher_only
def edit_assignment(request, assignment_id):
    teacher, denied = _teacher_or_denied(request)
    if denied:
        return denied
    assignment = get_object_or_404(Assignment, id=assignment_id, teacher=teacher,
        classroom__academic_year__status=AcademicYear.Status.ACTIVE,
        classroom__teacher_assignments__teacher=teacher)
    form = AssignmentCreateForm(request.POST if request.method == "POST" else None,
        request.FILES or None, instance=assignment)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request, action="assignment_updated", description=f"تکلیف «{assignment.title}» ویرایش شد.")
        return upload_success(request, "teacher_class_detail", classroom_id=assignment.classroom_id)
    return render_upload_form(request, "assignments/create_assignment.html", {
        "form": form, "classroom": assignment.classroom, "editing": True,
    })


@login_required
def download_teacher_feedback(request, submission_id):
    from core.feedback_access import download_feedback
    return download_feedback(request, AssignmentSubmission, submission_id, language=False)
