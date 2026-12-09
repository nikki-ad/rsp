from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from core.test_workflow_updates import WorkflowUpdateTests
from academic.models import Classroom, Enrollment
from notifications.models import Notification
from assignments.models import Assignment
from materials.models import EducationalMaterial


class ManagerContentBrowserTests(TestCase):
    setUpTestData = classmethod(WorkflowUpdateTests.setUpTestData.__func__)

    def setUp(self):
        self.teacher_user.first_name = 'سارا'
        self.teacher_user.last_name = 'معلم'
        self.teacher_user.save()
        self.other_user.first_name = 'مریم'
        self.other_user.last_name = 'دبیر'
        self.other_user.save()
        self.new_material = EducationalMaterial.objects.create(title='مطلب جدید دوم', content_type='text', content='متن', teacher=self.other)
        self.new_material.classrooms.add(self.classroom)
        self.new_assignment = Assignment.objects.create(title='تکلیف جدید دوم', teacher=self.other, classroom=self.classroom)
        old_time = timezone.now() - timedelta(days=1)
        EducationalMaterial.objects.filter(pk=self.material.pk).update(created_at=old_time)
        Assignment.objects.filter(pk=self.assignment.pk).update(created_at=old_time)
        self.extra_class = Classroom.objects.create(academic_year=self.year, grade=self.classroom.grade, name='کلاس دیگر', capacity=20)
        other = EducationalMaterial.objects.create(title='مطلب کلاس دیگر', teacher=self.teacher)
        other.classrooms.add(self.extra_class)
        Assignment.objects.create(title='تکلیف کلاس دیگر', teacher=self.teacher, classroom=self.extra_class)

    def test_both_manager_roles_can_browse_all_authors_in_order(self):
        admin = get_user_model().objects.create_user(username='system.admin', role='super_admin')
        for user in [self.manager, admin]:
            self.client.force_login(user)
            for kind in ['material', 'assignment']:
                response = self.client.get(reverse('manager_'+kind+'_classrooms'))
                self.assertContains(response,self.classroom.name)
                self.assertContains(response,self.extra_class.name)
                for route in ['manager_material_classrooms','manager_assignment_classrooms']:
                    self.assertContains(response,reverse(route))
            for kind,new,old in [('materials',self.new_material,self.material),('assignments',self.new_assignment,self.assignment)]:
                response = self.client.get(reverse('manager_class_'+kind,args=[self.classroom.pk]))
                self.assertEqual(response.status_code,200)
                self.assertEqual(list(response.context['page_obj']),[new,old])
                for name in ['سارا معلم','مریم دبیر']:
                    self.assertContains(response,name)
                self.assertNotContains(response,'مطلب کلاس دیگر')
                self.assertNotContains(response,'تکلیف کلاس دیگر')

    def test_non_managers_cannot_access_lists_or_class_content(self):
        for user in [self.teacher_user,self.student_user,self.finance]:
            self.client.force_login(user)
            for name,args in [('manager_material_classrooms',[]),('manager_assignment_classrooms',[]),('manager_class_materials',[self.classroom.pk]),('manager_class_assignments',[self.classroom.pk])]:
                self.assertEqual(self.client.get(reverse(name,args=args)).status_code,403)

    def test_archive_is_readable_and_empty_class_has_message(self):
        self.client.force_login(self.manager)
        self.year.status='archived';self.year.save()
        self.assertContains(self.client.get(reverse('manager_class_materials',args=[self.classroom.pk])),self.material.title)
        self.extra_class.materials.clear()
        self.assertContains(self.client.get(reverse('manager_class_materials',args=[self.extra_class.pk])),'هنوز محتوایی')

    def test_pagination_keeps_every_item_accessible(self):
        for i in range(31):
            Assignment.objects.create(title=f'تکلیف {i}',teacher=self.teacher,classroom=self.classroom)
        self.client.force_login(self.manager)
        url=reverse('manager_class_assignments',args=[self.classroom.pk])
        first=self.client.get(url).context['page_obj']
        second=self.client.get(url,{'page':2}).context['page_obj']
        self.assertEqual(len(first),30)
        self.assertEqual(len(second),3)
        self.assertEqual(len({x.pk for x in [*first,*second]}),33)

    def test_manager_can_publish_class_content_and_receive_assignment_reply(self):
        class_args = [self.extra_class.pk]
        self.client.force_login(self.manager)
        material_url = reverse("create_class_material", args=class_args)
        assignment_url = reverse("create_assignment", args=class_args)
        material_list = reverse("manager_class_materials", args=class_args)
        assignment_list = reverse("manager_class_assignments", args=class_args)
        self.assertContains(self.client.get(material_list), material_url)
        self.assertContains(self.client.get(assignment_list), assignment_url)

        self.assertRedirects(self.client.post(material_url, {
            "title": "مطلب مدیریت", "content_type": "text", "content": "متن مطلب",
        }), material_list)
        material = self.extra_class.materials.get(title="مطلب مدیریت")
        self.assertEqual(material.manager_author, self.manager)
        self.assertIsNone(material.teacher_id)


        enrollment = Enrollment.objects.get(student=self.student)
        enrollment.classroom = self.extra_class
        enrollment.save(update_fields=["classroom"])
        self.assertRedirects(self.client.post(assignment_url, {
            "title": "تکلیف مدیریت", "description": "متن تکلیف",
        }), assignment_list)
        assignment = self.extra_class.assignments.get(title="تکلیف مدیریت")
        self.assertEqual(assignment.manager_author, self.manager)
        self.assertIsNone(assignment.teacher_id)
        self.assertTrue(Notification.objects.filter(recipient=self.student_user, title__contains=assignment.title).exists())

        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse("student_material_list")), material.title)
        self.assertContains(self.client.get(reverse("student_assignment_list")), assignment.title)
        self.assertRedirects(self.client.post(reverse("submit_assignment", args=[assignment.pk]), {
            "answer_text": "پاسخ دانش‌آموز",
        }), reverse("student_dashboard"))
        self.assertTrue(Notification.objects.filter(recipient=self.manager, message__contains=assignment.title).exists())

    def test_creation_respects_classroom_and_role_permissions(self):
        for route in ["create_class_material", "create_assignment"]:
            url = reverse(route, args=[self.extra_class.pk])
            for user, status in [(self.student_user, 403), (self.teacher_user, 404)]:
                self.client.force_login(user)
                self.assertEqual(self.client.post(url, {}).status_code, status)

        self.client.force_login(self.manager)
        self.year.status = "archived"
        self.year.save(update_fields=["status"])
        for route in ["create_class_material", "create_assignment"]:
            self.assertEqual(self.client.post(reverse(route, args=[self.extra_class.pk]), {}).status_code, 404)
