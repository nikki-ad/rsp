from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.db.models import Q , Count
from notifications import constants as notification_constants
from .forms import MessageForm
from .models import Conversation, Message
from .services import get_or_create_conversation
from django.contrib.auth import get_user_model
from django.http import HttpResponseForbidden
from notifications.services import create_notification
from accounts.choices import Role
from accounts.permissions import is_language_teacher
from django.urls import reverse
from academic.models import AcademicYear, Enrollment


User = get_user_model()


def can_message_class_students(user):
    return user.role == Role.TEACHER and hasattr(user, "teacher_profile") and not is_language_teacher(user)


def class_student_contacts(teacher):
    enrollments = Enrollment.objects.filter(
        is_active=True,
        academic_year__status=AcademicYear.Status.ACTIVE,
        classroom__academic_year__status=AcademicYear.Status.ACTIVE,
        classroom__teacher_assignments__teacher=teacher,
    )
    return User.objects.filter(
        is_active=True,
        student_profile__in=enrollments.values("student_id"),
    )


@login_required
def conversation_list(request):

    channel = request.GET.get("channel", Conversation.Channel.GENERAL)
    if channel not in Conversation.Channel.values:
        channel = Conversation.Channel.GENERAL

    conversations = (
        Conversation.objects.filter(
            Q(participant_1=request.user)
            | Q(participant_2=request.user)
        ).filter(channel=channel).exclude(
            Q(participant_1__role=Role.OPERATOR) | Q(participant_2__role=Role.OPERATOR)
        )
        .annotate(
            unread_count=Count(
                "messages",
                filter=(
                    Q(messages__is_read=False)
                    & ~Q(messages__sender=request.user)
                ),
            )
        )
        .order_by("-last_message_at", "-updated_at")
    )

    contacts = User.objects.none()
    if channel == Conversation.Channel.GENERAL and hasattr(request.user, "student_profile"):
        student = request.user.student_profile
        contacts = User.objects.filter(
            Q(is_superuser=True)
            | Q(role__in=[Role.SUPER_ADMIN, Role.SCHOOL_MANAGER])
            | Q(
                teacher_profile__is_language_teacher=False,
                teacher_profile__class_assignments__classroom__enrollments__student=student,
                teacher_profile__class_assignments__classroom__enrollments__is_active=True,
                teacher_profile__class_assignments__classroom__academic_year__status=AcademicYear.Status.ACTIVE,
            ),
            is_active=True,
        ).exclude(id=request.user.id).distinct().order_by("role", "first_name", "last_name")

    return render(
        request,
        "messaging/conversation_list.html",
        {
            "conversations": conversations,
            "channel": channel,
            "contacts": contacts,
            "can_message_class_students": can_message_class_students(request.user),
        }
    )



@login_required
def start_conversation(request, user_id):

    other_user = get_object_or_404(
        User.objects.exclude(role=Role.OPERATOR),
        id=user_id,
        is_active=True,
    )

    if ((is_language_teacher(request.user) and hasattr(other_user, "student_profile"))
            or (is_language_teacher(other_user) and hasattr(request.user, "student_profile"))):
        return HttpResponseForbidden("گفت‌وگو با معلم زبان از بخش واحد زبان انجام می‌شود.")

    # مدیر و سوپرادمین می‌توانند با هر کاربر فعالی گفتگو کنند.
    if (
        request.user.is_superuser
        or request.user.role in [
            Role.SUPER_ADMIN,
            Role.SCHOOL_MANAGER,
        ]
    ):
        allowed = True

    else:
        allowed = False

        # دانش‌آموز → فقط معلم کلاس خودش در سال تحصیلی فعال
        if (
            hasattr(request.user, "student_profile")
        ):
            if other_user.is_school_admin:
                allowed = True
            elif hasattr(other_user, "teacher_profile"):
                student = request.user.student_profile
                teacher = other_user.teacher_profile
                allowed = Enrollment.objects.filter(
                    student=student,
                    is_active=True,
                    academic_year__status=AcademicYear.Status.ACTIVE,
                    classroom__teacher_assignments__teacher=teacher,
                ).exists()

        # معلم → فقط دانش‌آموز کلاس‌های خودش در سال تحصیلی فعال
        elif can_message_class_students(request.user):
            allowed = class_student_contacts(request.user.teacher_profile).filter(
                pk=other_user.pk,
            ).exists()

    if not allowed:
        return HttpResponseForbidden(
            "شما اجازه شروع گفتگو با این کاربر را ندارید."
        )

    conversation, created = get_or_create_conversation(
        request.user,
        other_user,
        channel=Conversation.Channel.GENERAL,
    )

    return redirect(
        "chat_view",
        conversation_id=conversation.id,
    )


@login_required
def start_language_conversation(request, user_id):
    other_user = get_object_or_404(User.objects.exclude(role=Role.OPERATOR), id=user_id, is_active=True)
    allowed = request.user.is_school_admin
    if not allowed and hasattr(request.user, "student_profile") and hasattr(other_user, "teacher_profile"):
        allowed = request.user.student_profile.language_groups.filter(
            teachers=other_user.teacher_profile, is_active=True, academic_year__status="active"
        ).exists()
    if not allowed and hasattr(request.user, "teacher_profile") and hasattr(other_user, "student_profile"):
        allowed = request.user.teacher_profile.language_groups.filter(
            students=other_user.student_profile, is_active=True, academic_year__status="active"
        ).exists()
    if not allowed:
        return HttpResponseForbidden("شما اجازه گفت‌وگوی واحد زبان با این کاربر را ندارید.")
    conversation, _ = get_or_create_conversation(
        request.user, other_user, channel=Conversation.Channel.LANGUAGE
    )
    return redirect("chat_view", conversation_id=conversation.id)

@login_required
def chat_view(request, conversation_id):

    conversation = get_object_or_404(
        Conversation,
        id=conversation_id,
    )

    if request.user not in [
        conversation.participant_1,
        conversation.participant_2,
    ]:
        return redirect("conversation_list")

    other_user = conversation.participant_2 if conversation.participant_1 == request.user else conversation.participant_1
    if other_user.role == Role.OPERATOR:
        return HttpResponseForbidden()
    if conversation.channel == Conversation.Channel.GENERAL and (
        (is_language_teacher(request.user) and hasattr(other_user, "student_profile"))
        or (is_language_teacher(other_user) and hasattr(request.user, "student_profile"))
    ):
        return HttpResponseForbidden("گفت‌وگو با معلم زبان از بخش واحد زبان انجام می‌شود.")

    messages = conversation.messages.all().order_by(
        "created_at",
    )

    conversation.messages.filter(
        is_read=False,
    ).exclude(
        sender=request.user,
    ).update(
        is_read=True,
    )

    if request.method == "POST":

        form = MessageForm(
            request.POST,
            request.FILES,
        )

        if form.is_valid():

            message = form.save(commit=False)

            message.conversation = conversation
            message.sender = request.user

            message.save()
            form.save_attachments(message)

            conversation.last_message = message
            conversation.last_message_at = message.created_at

            conversation.save()
            if conversation.participant_1 == request.user:
                recipient = conversation.participant_2
            else:
                recipient = conversation.participant_1

            sender_name = (
                request.user.get_full_name()
                or request.user.username
            )

            create_notification(
                recipient=recipient,
                notification_type=notification_constants.MESSAGE,   
                title=f"پیام جدید از {sender_name}",
                message=message.text or "یک فایل برای شما ارسال شده است.",
                url=reverse(
                    "chat_view",
                    args=[conversation.id],
                ),
            )

            return redirect(
                "chat_view",
                conversation_id=conversation.id,
            )

    else:

        form = MessageForm()

    return render(
        request,
        "messaging/chat.html",
        {
            "conversation": conversation,
            "chat_messages": messages,
            "form": form,
        }
    )

@login_required
def user_list_for_messaging(request):

    if request.user.is_school_admin:
        users = User.objects.filter(is_active=True)
    elif can_message_class_students(request.user):
        users = class_student_contacts(request.user.teacher_profile)
    else:
        return HttpResponseForbidden(
            "شما اجازه دسترسی به این صفحه را ندارید."
        )

    query = (request.GET.get("q") or "").strip()
    users = users.exclude(
        id=request.user.id,
    ).exclude(role=Role.OPERATOR).order_by(
        "role",
        "first_name",
        "last_name",
        "username",
    )
    if query:
        users = users.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query)
            | Q(username__icontains=query)
        )

    return render(
        request,
        "messaging/user_list.html",
        {
            "users": users,
            "query": query,
        }
    )
