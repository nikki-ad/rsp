from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core import test_uploads_and_dates as fixtures
from .models import Conversation, Message


class InboxTests(TestCase):
    setUpTestData = classmethod(fixtures.UploadTests.setUpTestData.__func__)
    setUp = fixtures.UploadTests.setUp

    def setUp(self):
        fixtures.UploadTests.setUp(self)
        self.manager = get_user_model().objects.create_user(username="school_manager_test", role="school_manager")
        self.other_manager = get_user_model().objects.create_user(username="empty_contact_only", role="school_manager")

    def conversation(self, first, second, channel="general"):
        return Conversation.objects.create(participant_1=first, participant_2=second, channel=channel)

    def msg(self, conversation, sender, text, age, read=False):
        msg = Message.objects.create(conversation=conversation, sender=sender, text=text, is_read=read)
        Message.objects.filter(pk=msg.pk).update(created_at=timezone.now() - timedelta(minutes=age))
        return msg

    def test_empty_contacts_hidden_until_real_message_and_contacts_separate(self):
        self.client.force_login(self.suser)
        contact_url = reverse("user_list_for_messaging")
        self.assertContains(self.client.get(contact_url), self.other_manager.username)
        response = self.client.get(reverse("start_conversation", args=[self.other_manager.pk]))
        self.assertEqual(response.status_code, 302)
        page = self.client.get(response.url)
        self.assertContains(page, "هنوز پیامی ارسال نشده")
        inbox = self.client.get(reverse("conversation_list"))
        self.assertNotContains(inbox, self.other_manager.username)
        self.assertEqual(len(inbox.context["conversations"]), 0)
        self.assertEqual(self.client.post(response.url, {"text": ""}).status_code, 200)
        self.assertEqual(len(self.client.get(reverse("conversation_list")).context["conversations"]), 0)
        self.assertEqual(self.client.post(response.url, {"text": "first real message"}).status_code, 302)
        inbox = self.client.get(reverse("conversation_list"))
        self.assertContains(inbox, self.other_manager.username)
        self.assertContains(inbox, "first real message")
        self.assertEqual(inbox.context["unread_total"], 0)

    def test_unread_first_latest_actual_message_cross_channel_and_read_only_for_recipient(self):
        school = self.conversation(self.suser, self.tuser)
        language = self.conversation(self.suser, self.tuser, "language")
        manager = self.conversation(self.suser, self.manager)
        empty = self.conversation(self.suser, self.other_manager)
        incoming = self.msg(school, self.tuser, "older unread", 30)
        another = self.msg(school, self.tuser, "recent unread", 20)
        outgoing = self.msg(school, self.suser, "outgoing remains unread", 15)
        self.msg(language, self.tuser, "language unread", 5)
        self.msg(manager, self.manager, "newest already read", 1, True)
        self.client.force_login(self.suser)
        inbox = self.client.get(reverse("conversation_list"))
        self.assertEqual([c.pk for c in inbox.context["conversations"]], [language.pk, school.pk, manager.pk])
        self.assertEqual(inbox.context["unread_total"], 3)
        self.assertEqual(inbox.context["general_unread"], 2)
        self.assertEqual(inbox.context["language_unread"], 1)
        self.assertContains(inbox, "rsp-unread-dot")
        self.assertContains(inbox, "outgoing remains unread")
        self.assertNotContains(inbox, self.other_manager.username)
        only = self.client.get(reverse("conversation_list"), {"filter": "unread", "fragment": "list"})
        self.assertEqual([c.pk for c in only.context["conversations"]], [language.pk, school.pk])
        self.assertIn("no-store", only["Cache-Control"])
        chat = self.client.get(reverse("chat_view", args=[school.pk]))
        self.assertEqual(chat.status_code, 200)
        self.assertContains(chat, "older unread")
        self.assertContains(chat, "recent unread")
        revision = chat.context["thread_revision"]
        unchanged = self.client.get(reverse("chat_view", args=[school.pk]), {"fragment":"thread", "revision":revision})
        self.assertEqual(unchanged.status_code, 204)
        self.assertLess(chat.content.index(b"older unread"), chat.content.index(b"recent unread"))
        incoming.refresh_from_db(); another.refresh_from_db(); outgoing.refresh_from_db()
        self.assertTrue(incoming.is_read and another.is_read)
        self.assertFalse(outgoing.is_read)
        self.assertEqual(self.client.get(reverse("conversation_list")).context["unread_total"], 1)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("chat_view", args=[school.pk]), {"fragment":"thread"}).status_code, 302)
        outgoing.refresh_from_db()
        self.assertFalse(outgoing.is_read)
        self.client.force_login(self.tuser)
        self.client.get(reverse("chat_view", args=[school.pk]), {"fragment":"thread"})
        outgoing.refresh_from_db()
        self.assertTrue(outgoing.is_read)

    def test_manager_teacher_and_language_contacts_use_existing_access(self):
        self.client.force_login(self.tuser)
        self.assertContains(self.client.get(reverse("user_list_for_messaging"), {"channel":"language"}), self.suser.username)
        self.assertNotContains(self.client.get(reverse("user_list_for_messaging")), self.outsider.username)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("conversation_list")).status_code, 200)
        self.assertContains(self.client.get(reverse("user_list_for_messaging")), self.tuser.username)
        self.client.force_login(self.suser)
        self.assertContains(self.client.get(reverse("user_list_for_messaging"), {"channel":"language"}), self.tuser.username)
