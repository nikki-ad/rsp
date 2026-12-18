from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.db.models import Q, Count, Exists, OuterRef, Subquery, Case, When, Value, IntegerField, Max
from django.db import transaction
from django.views.decorators.cache import never_cache
from notifications import constants as notification_constants
from .forms import MessageForm
from .models import Conversation, Message
from .services import get_or_create_conversation
from django.contrib.auth import get_user_model
from django.http import HttpResponseForbidden, HttpResponse
from hashlib import sha256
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


def visible_conversations(user):
    conversations = Conversation.objects.filter(
        Q(participant_1=user) | Q(participant_2=user)
    ).exclude(Q(participant_1__role=Role.OPERATOR) | Q(participant_2__role=Role.OPERATOR))
    if is_language_teacher(user):
        conversations = conversations.exclude(
            Q(channel=Conversation.Channel.GENERAL) &
            (Q(participant_1__student_profile__isnull=False) | Q(participant_2__student_profile__isnull=False))
        )
    elif hasattr(user, "student_profile"):
        conversations = conversations.exclude(
            Q(channel=Conversation.Channel.GENERAL) &
            (Q(participant_1__teacher_profile__is_language_teacher=True) |
             Q(participant_2__teacher_profile__is_language_teacher=True))
        )
    # Use actual messages, not the nullable/stale cached last_message pointer.
    return conversations.filter(Exists(Message.objects.filter(conversation_id=OuterRef("pk"))))


def contact_candidates(user, channel):
    if user.is_school_admin:
        users = User.objects.filter(is_active=True)
    elif channel == Conversation.Channel.LANGUAGE:
        if hasattr(user, "student_profile"):
            users = User.objects.filter(teacher_profile__language_groups__students=user.student_profile,
                teacher_profile__language_groups__is_active=True,
                teacher_profile__language_groups__academic_year__status="active", is_active=True)
        elif hasattr(user, "teacher_profile"):
            users = User.objects.filter(student_profile__language_groups__teachers=user.teacher_profile,
                student_profile__language_groups__is_active=True,
                student_profile__language_groups__academic_year__status="active", is_active=True)
        else:
            return User.objects.none()
    elif hasattr(user, "student_profile"):
        users = User.objects.filter(
            Q(is_superuser=True) | Q(role__in=[Role.SUPER_ADMIN, Role.SCHOOL_MANAGER]) |
            Q(teacher_profile__is_language_teacher=False,
              teacher_profile__class_assignments__classroom__enrollments__student=user.student_profile,
              teacher_profile__class_assignments__classroom__enrollments__is_active=True,
              teacher_profile__class_assignments__classroom__academic_year__status=AcademicYear.Status.ACTIVE),
            is_active=True,
        )
    elif can_message_class_students(user):
        users = class_student_contacts(user.teacher_profile)
    else:
        return User.objects.none()
    if channel == Conversation.Channel.GENERAL and hasattr(user, "student_profile"):
        users = users.exclude(teacher_profile__is_language_teacher=True)
    return users.exclude(pk=user.pk).exclude(role=Role.OPERATOR).distinct()


@login_required
@never_cache
def conversation_list(request):
    channel = request.GET.get("channel", "all")
    if channel not in ("all", *Conversation.Channel.values):
        channel = "all"
    unread_only = request.GET.get("filter") == "unread"
    query = (request.GET.get("q") or "").strip()[:100]
    base = visible_conversations(request.user)
    counts = dict(base.order_by().values_list("channel").annotate(
        total=Count("messages", filter=Q(messages__is_read=False) & ~Q(messages__sender=request.user))
    ))
    latest = Message.objects.filter(conversation_id=OuterRef("pk")).order_by("-created_at", "-pk")
    conversations = base.select_related("participant_1", "participant_2").annotate(
        unread_count=Count("messages", filter=Q(messages__is_read=False) & ~Q(messages__sender=request.user)),
        latest_at=Subquery(latest.values("created_at")[:1]),
        latest_text=Subquery(latest.values("text")[:1]),
        latest_sender=Subquery(latest.values("sender_id")[:1]),
    ).annotate(unread_first=Case(When(unread_count__gt=0, then=Value(1)), default=Value(0),
        output_field=IntegerField()))
    if channel != "all":
        conversations = conversations.filter(channel=channel)
    if query:
        conversations = conversations.filter(
            Q(participant_1=request.user, participant_2__first_name__icontains=query) |
            Q(participant_1=request.user, participant_2__last_name__icontains=query) |
            Q(participant_1=request.user, participant_2__username__icontains=query) |
            Q(participant_2=request.user, participant_1__first_name__icontains=query) |
            Q(participant_2=request.user, participant_1__last_name__icontains=query) |
            Q(participant_2=request.user, participant_1__username__icontains=query)
        )
    if unread_only:
        conversations = conversations.filter(unread_count__gt=0)
    conversations = conversations.order_by("-unread_first", "-latest_at", "-pk")
    context = {
        "conversations": conversations, "channel": channel, "query": query,
        "unread_only": unread_only, "unread_total": sum(counts.values()),
        "general_unread": counts.get("general", 0), "language_unread": counts.get("language", 0),
        "can_start_general": contact_candidates(request.user, Conversation.Channel.GENERAL).exists(),
        "can_start_language": contact_candidates(request.user, Conversation.Channel.LANGUAGE).exists(),
    }
    template = "messaging/conversation_rows.html" if request.GET.get("fragment") == "list" else "messaging/conversation_list.html"
    return render(request, template, context)


@login_required
def start_conversation(request, user_id):

    other_user = get_object_or_404(
        User.objects.exclude(role=Role.OPERATOR).exclude(pk=request.user.pk),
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
    other_user = get_object_or_404(User.objects.exclude(role=Role.OPERATOR).exclude(pk=request.user.pk), id=user_id, is_active=True)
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

def thread_revision(total, read, last_update):
    return sha256(f"{total}:{read}:{last_update}".encode()).hexdigest()


@login_required
@never_cache
@transaction.atomic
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

    if request.method == "GET":
        fragment = request.GET.get("fragment") == "thread"
        if fragment and request.GET.get("revision"):
            current = conversation.messages.aggregate(
                total=Count("pk"), read=Count("pk", filter=Q(is_read=True)), last_update=Max("updated_at")
            )
            if request.GET["revision"] == thread_revision(**current):
                return HttpResponse(status=204)
        chat_messages = list(conversation.messages.select_related("sender").order_by("created_at", "pk"))
        unread_ids = []
        for message in chat_messages:
            if not message.is_read and message.sender_id != request.user.pk:
                unread_ids.append(message.pk)
                message.is_read = True
        if unread_ids:
            conversation.messages.filter(pk__in=unread_ids).update(is_read=True)
        revision = thread_revision(len(chat_messages), sum(message.is_read for message in chat_messages),
                                   max((message.updated_at for message in chat_messages), default=None))
        if fragment:
            return render(request, "messaging/chat_thread.html",
                          {"chat_messages": chat_messages, "thread_revision": revision})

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

            Conversation.objects.filter(pk=conversation.pk).filter(
                Q(last_message_at__isnull=True) | Q(last_message_at__lte=message.created_at)
            ).update(last_message=message, last_message_at=message.created_at)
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
            "chat_messages": (chat_messages if request.method == "GET" else
                              conversation.messages.select_related("sender").order_by("created_at", "pk")),
            "other_user": other_user,
            "thread_revision": revision if request.method == "GET" else "",
            "form": form,
        }
    )

@login_required
@never_cache
def user_list_for_messaging(request):
    channel = request.GET.get("channel", Conversation.Channel.GENERAL)
    if channel not in Conversation.Channel.values:
        channel = Conversation.Channel.GENERAL
    if not (request.user.is_school_admin or hasattr(request.user, "student_profile") or
            (hasattr(request.user, "teacher_profile") and
             (channel == Conversation.Channel.LANGUAGE or can_message_class_students(request.user)))):
        return HttpResponseForbidden("شما اجازه دسترسی به این صفحه را ندارید.")
    users = contact_candidates(request.user, channel)
    query = (request.GET.get("q") or "").strip()[:100]
    for word in query.split():
        users = users.filter(Q(first_name__icontains=word) | Q(last_name__icontains=word) |
                             Q(username__icontains=word))
    return render(request, "messaging/user_list.html", {
        "users": users.order_by("role", "first_name", "last_name", "username"),
        "query": query, "channel": channel,
    })
