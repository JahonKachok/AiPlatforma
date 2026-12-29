import json

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Discipline, User
from apps.projects.models import Project, ProjectMember, Section, SubObject

from .models import Task, TaskComment


class TaskFlowTests(TestCase):
    def setUp(self):
        self.creator = User.objects.create_user(email="creator@example.com", password="pw12345!", full_name="Creator", role=User.Role.MANAGER)
        self.assignee = User.objects.create_user(email="assignee@example.com", password="pw12345!", full_name="Assignee", role=User.Role.DESIGNER)
        self.other = User.objects.create_user(email="other@example.com", password="pw12345!", full_name="Other", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="P1", created_by=self.creator)
        for u in [self.creator, self.assignee, self.other]:
            ProjectMember.objects.create(project=self.project, user=u)
        self.task = Task.objects.create(title="Do the thing", project=self.project, assignee=self.assignee, creator=self.creator)

    def test_board_object_filter_and_calendar(self):
        from datetime import date
        obj = SubObject.objects.create(project=self.project, name="Block 17")
        self.task.sub_object = obj
        self.task.deadline = date.today()
        self.task.save()
        self.client.force_login(self.creator)
        for view in ("calendar", "list", "kanban"):
            response = self.client.get(reverse("tasks:board"), {"view": view, "object": obj.pk})
            self.assertContains(response, "Do the thing")
            self.assertContains(response, "Block 17")
        self.assertContains(self.client.get(reverse("tasks:detail", args=[self.task.pk]) + "?drawer=1"), "Block 17")

    def test_drawer_edit_stays_in_panel(self):
        self.client.force_login(self.creator)
        detail = reverse("tasks:detail", args=[self.task.pk]) + "?drawer=1"
        edit = reverse("tasks:update", args=[self.task.pk]) + "?drawer=1"
        self.assertContains(self.client.get(detail), f'href="{edit}" target="_self"')
        form = self.client.get(edit)
        self.assertEqual(form.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertContains(form, f'href="{detail}" target="_self"')
        self.assertContains(self.client.post(edit, {}), 'method="post" target="_self"')
        response = self.client.post(edit, {
            "title": "Updated", "project": self.project.pk, "assignee": self.assignee.pk,
            "priority": self.task.priority, "status": self.task.status,
        })
        self.assertRedirects(response, detail + "&saved=1")
        self.task.refresh_from_db()
        self.assertEqual(self.task.title, "Updated")

    def test_kanban_status_update(self):
        self.client.force_login(self.assignee)
        response = self.client.post(reverse("tasks:update_status", args=[self.task.pk]), {"status": "in_progress"})
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "in_progress")

    def test_invalid_status_is_ignored(self):
        self.client.force_login(self.assignee)
        self.client.post(reverse("tasks:update_status", args=[self.task.pk]), {"status": "not_a_status"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "new")

    def test_comment_owner_can_delete(self):
        comment = TaskComment.objects.create(task=self.task, user=self.assignee, content="hi")
        self.client.force_login(self.assignee)
        self.client.post(reverse("tasks:delete_comment", args=[self.task.pk, comment.pk]))
        self.assertFalse(TaskComment.objects.filter(pk=comment.pk).exists())

    def test_non_owner_cannot_delete_comment(self):
        comment = TaskComment.objects.create(task=self.task, user=self.assignee, content="hi")
        self.client.force_login(self.other)
        response = self.client.post(reverse("tasks:delete_comment", args=[self.task.pk, comment.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(TaskComment.objects.filter(pk=comment.pk).exists())

    def test_comment_delete_rejects_get(self):
        """GET bilan o'chirib bo'lmasligi kerak — aks holda <img src=...>
        joylab CSRF orqali izohlarni o'chirtirish mumkin edi."""
        comment = TaskComment.objects.create(task=self.task, user=self.assignee, content="hi")
        self.client.force_login(self.assignee)
        response = self.client.get(reverse("tasks:delete_comment", args=[self.task.pk, comment.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(TaskComment.objects.filter(pk=comment.pk).exists())

    def test_plain_member_cannot_delete_or_edit_the_task(self):
        """Loyihani faqat ko'ra oladigan a'zo boshqalarning vazifasini o'chira olmaydi."""
        ProjectMember.objects.filter(project=self.project, user=self.other).update(can_edit=False)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("tasks:delete", args=[self.task.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("tasks:update", args=[self.task.pk])).status_code, 403)
        self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())

    def test_creator_can_delete_the_task(self):
        self.client.force_login(self.creator)
        self.client.post(reverse("tasks:delete", args=[self.task.pk]))
        self.assertFalse(Task.objects.filter(pk=self.task.pk).exists())

    def test_task_hidden_from_non_project_member(self):
        outsider = User.objects.create_user(email="outsider2@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER)
        self.client.force_login(outsider)
        response = self.client.get(reverse("tasks:detail", args=[self.task.pk]))
        self.assertEqual(response.status_code, 404)


class TaskAssignmentGrantsProjectVisibilityTests(TestCase):
    """Assigning a task to someone who isn't a project member yet should
    implicitly grant them at least view access — otherwise they couldn't see
    the work they were just assigned (a real bug this locks in against)."""

    def setUp(self):
        self.manager = User.objects.create_user(email="mgr@example.com", password="pw12345!", full_name="Manager", role=User.Role.MANAGER)
        self.newcomer = User.objects.create_user(email="newcomer@example.com", password="pw12345!", full_name="Newcomer", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="Fresh project", created_by=self.manager)

    def test_assigning_task_adds_assignee_as_project_member(self):
        self.assertFalse(ProjectMember.objects.filter(project=self.project, user=self.newcomer).exists())

        self.client.force_login(self.manager)
        self.client.post(reverse("tasks:create"), {
            "title": "Do the new thing", "project": self.project.pk, "assignee": self.newcomer.pk,
            "status": "new", "priority": "medium",
        })

        self.assertTrue(ProjectMember.objects.filter(project=self.project, user=self.newcomer).exists())

        self.client.force_login(self.newcomer)
        response = self.client.get(reverse("projects:detail", args=[self.project.pk]))
        self.assertEqual(response.status_code, 200)


class TaskFormCascadeTests(TestCase):
    """The create/edit form's Project -> Object -> Pod object -> Section cascade,
    and the Assignee list narrowing to employees who actually have the selected
    section's discipline (e.g. only architects once an AR section is picked),
    are driven by a JSON blob injected into the page. Lock in its shape."""

    def setUp(self):
        self.manager = User.objects.create_user(
            email="mgr2@example.com", password="pw12345!", full_name="Manager", role=User.Role.MANAGER,
        )
        self.architect = User.objects.create_user(
            email="architect@example.com", password="pw12345!", full_name="Architect", role=User.Role.DESIGNER,
        )
        self.engineer = User.objects.create_user(
            email="engineer@example.com", password="pw12345!", full_name="Engineer", role=User.Role.DESIGNER,
        )
        self.ar, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Architecture"})
        self.kr, _ = Discipline.objects.get_or_create(code="KR", defaults={"name": "Structural"})
        self.architect.disciplines.add(self.ar)
        self.engineer.disciplines.add(self.kr)

        self.project = Project.objects.create(name="Cascade project", created_by=self.manager)
        self.building = SubObject.objects.create(project=self.project, name="Bino 1")
        self.pod = SubObject.objects.create(project=self.project, name="KPP", parent=self.building)
        self.section = Section.objects.create(
            project=self.project, sub_object=self.pod, discipline=self.ar, name="Arxitektura bo'limi",
        )

    def _cascade_data(self, response):
        marker = "window.TASK_FORM_CASCADE = "
        content = response.content.decode()
        start = content.index(marker) + len(marker)
        end = content.index(";</script>", start)
        return json.loads(content[start:end])

    def test_create_form_includes_cascade_data(self):
        # «Новая задача» endi Pult oynasida; cascade ma'lumoti tahrirlash formasida qoladi
        task = Task.objects.create(title="x", project=self.project, creator=self.manager)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("tasks:update", args=[task.pk]))
        data = self._cascade_data(response)

        sub_object_ids = {so["id"] for so in data["subObjects"]}
        self.assertIn(str(self.building.pk), sub_object_ids)
        self.assertIn(str(self.pod.pk), sub_object_ids)
        pod_entry = next(so for so in data["subObjects"] if so["id"] == str(self.pod.pk))
        self.assertEqual(pod_entry["parent_id"], str(self.building.pk))

        section_entry = next(s for s in data["sections"] if s["id"] == str(self.section.pk))
        self.assertEqual(section_entry["sub_object_id"], str(self.pod.pk))
        self.assertEqual(section_entry["discipline_id"], str(self.ar.pk))

        ar_users = {u["id"] for u in data["disciplineUsers"][str(self.ar.pk)]}
        self.assertEqual(ar_users, {str(self.architect.pk)})
        kr_users = {u["id"] for u in data["disciplineUsers"][str(self.kr.pk)]}
        self.assertEqual(kr_users, {str(self.engineer.pk)})

    def test_edit_form_includes_cascade_data(self):
        task = Task.objects.create(
            title="Draw the facade", project=self.project, section=self.section,
            assignee=self.architect, creator=self.manager,
        )
        self.client.force_login(self.manager)
        response = self.client.get(reverse("tasks:update", args=[task.pk]))
        data = self._cascade_data(response)
        self.assertTrue(any(s["id"] == str(self.section.pk) for s in data["sections"]))


class TaskAssigneeFromCompositionTests(TestCase):
    """«Новая задача»: ijrochi faqat loyiha tarkibiga biriktirilganlardan."""

    def setUp(self):
        from apps.pult.models import PlanRow

        self.manager = User.objects.create_user(email="m3@example.com", password="pw12345!", full_name="Manager", role=User.Role.MANAGER)
        self.member = User.objects.create_user(email="in@example.com", password="pw12345!", full_name="Ali Valiev", role=User.Role.DESIGNER)
        self.outsider = User.objects.create_user(email="out@example.com", password="pw12345!", full_name="Outsider", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="Composition project", created_by=self.manager)
        PlanRow.objects.create(id=1, project=self.project, wbs="1.1", code="AR", name="AR", kind="Раздел", owner="Ali Valiev")

    def _post(self, assignee):
        self.client.force_login(self.manager)
        return self.client.post(reverse("tasks:create"), {
            "title": "Facade", "project": self.project.pk, "assignee": assignee.pk,
            "status": Task.Status.NEW, "priority": Task.Priority.MEDIUM,
        })

    def test_form_lists_composition_members(self):
        from .views import _task_form_cascade_json

        data = json.loads(_task_form_cascade_json(self.manager))
        self.assertEqual(data["projectMembers"][str(self.project.pk)], [str(self.member.pk)])

    def test_new_task_opens_the_pult_modal(self):
        self.client.force_login(self.manager)
        target = reverse("pult:section_work") + "?new=1"
        self.assertRedirects(self.client.get(reverse("tasks:create")), target, fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("tasks:board")), f'href="{target}"')
        self.assertContains(self.client.get(target), "?embed=1&amp;new=1#work")

    def test_member_can_be_assigned(self):
        self._post(self.member)
        self.assertTrue(Task.objects.filter(title="Facade", assignee=self.member).exists())

    def test_outsider_is_rejected(self):
        response = self._post(self.outsider)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Task.objects.filter(title="Facade").exists())


class TaskDetailPultFlowTests(TestCase):
    """Vazifa sahifasi Pult oqimi bilan yuradi: muddat → ish → hisobot → topshirish → qabul."""

    def setUp(self):
        from unittest import mock

        patcher = mock.patch("apps.notifications.tasks.send_notification_email.delay")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.admin = User.objects.create_user(email="admin-d@example.com", role=User.Role.ADMIN)
        self.gip = User.objects.create_user(email="gip-d@example.com", password="pw12345!", full_name="Gip", role=User.Role.GIP)
        self.worker = User.objects.create_user(email="worker-d@example.com", password="pw12345!", full_name="Worker", role=User.Role.DESIGNER)
        self.project = Project.objects.create(name="PD", created_by=self.gip)
        for u in (self.gip, self.worker):
            ProjectMember.objects.create(project=self.project, user=u)
        self.task = Task.objects.create(title="AR sheets", project=self.project, assignee=self.worker, creator=self.gip)
        self.detail = reverse("tasks:detail", args=[self.task.pk])
        self.action = reverse("tasks:pult_action", args=[self.task.pk])

    def act(self, user, action, **data):
        self.client.force_login(user)
        return self.client.post(self.action, {"action": action, **data})

    def status(self):
        self.task.workflow.refresh_from_db()
        return self.task.workflow.status

    def keys(self, user):
        self.client.force_login(user)
        response = self.client.get(self.detail)
        self.assertEqual(response.status_code, 200)
        return [a["key"] for a in response.context["card"]["actions"]]

    def test_full_cycle_from_detail_page(self):
        self.assertIn("accept_own", self.keys(self.worker))
        self.assertNotIn("approve_days", self.keys(self.worker))
        self.act(self.worker, "accept_own", days="5")
        self.assertEqual(self.status(), "На согласовании")
        self.assertNotIn("approve_days", self.keys(self.gip))
        self.assertIn("approve_days", self.keys(self.admin))
        self.act(self.admin, "approve_days")
        self.assertEqual(self.status(), "В работе")
        self.act(self.worker, "report", done="40", note="half of the sheets")
        self.task.workflow.refresh_from_db()
        self.assertAlmostEqual(self.task.workflow.done, 0.4)
        self.act(self.worker, "submit", src="on")
        self.assertEqual(self.status(), "На проверке")
        self.act(self.admin, "review_ok")
        self.assertEqual(self.status(), "Принята")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.COMPLETED)

    def test_assignee_cannot_accept_own_work(self):
        self.act(self.worker, "accept_own", days="5")
        self.act(self.admin, "approve_days")
        self.act(self.worker, "submit")
        response = self.act(self.worker, "review_ok")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.status(), "На проверке")

    def test_old_review_flow_is_gone_from_the_page(self):
        self.client.force_login(self.gip)
        html = self.client.get(self.detail).content.decode()
        self.assertNotIn("review-submit-modal", html)
        self.assertNotIn(reverse("tasks:send_for_approval", args=[self.task.pk]), html)


class TaskAttachmentLongNameTests(TestCase):
    """Uzun loyiha/vazifa/fayl nomlari bilan ham fayl yuklanadi (SuspiciousFileOperation bo'lmaydi)."""

    def setUp(self):
        import shutil
        import tempfile

        from django.test import override_settings

        media = tempfile.mkdtemp(prefix="tasks-test-")
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user(email="long@example.com", password="pw12345!", full_name="Jahongir Beshimov Uzun Ism", role=User.Role.MANAGER)
        self.project = Project.objects.create(name="Sardor Elmirzayev " * 4, created_by=self.user)
        ProjectMember.objects.create(project=self.project, user=self.user)
        self.task = Task.objects.create(
            title="ИИ — Инженерные изыскания (геодезия, геология) " * 3,
            project=self.project, assignee=self.user, creator=self.user,
        )

    def test_long_names_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .models import TaskAttachment

        self.client.force_login(self.user)
        name = "Очень длинное имя файла технического задания " * 4 + ".xlsx"
        self.client.post(reverse("tasks:upload_attachment", args=[self.task.pk]),
                         {"file": SimpleUploadedFile(name, b"data")})
        attachment = TaskAttachment.objects.get(task=self.task)
        self.assertLessEqual(len(attachment.file.name), 500)
        self.assertTrue(attachment.file.name.endswith(".xlsx"))
        self.assertEqual(attachment.filename, name)


class TaskAttachmentInDocumentsTests(TestCase):
    """16.12.2026: vazifaga yuklangan fayl «Документы»da ham ko'rinadi."""

    def setUp(self):
        import shutil
        import tempfile

        from django.test import override_settings

        media = tempfile.mkdtemp(prefix="tasks-docs-")
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user(email="docs@example.com", password="pw12345!", full_name="Docs User", role=User.Role.MANAGER)
        self.project = Project.objects.create(name="Docs project", created_by=self.user)
        ProjectMember.objects.create(project=self.project, user=self.user)
        self.task = Task.objects.create(title="АР — Архитектура", project=self.project, assignee=self.user, creator=self.user)

    def _upload(self, name, data=b"data"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.user)
        return self.client.post(reverse("tasks:upload_attachment", args=[self.task.pk]), {"file": SimpleUploadedFile(name, data)})

    def test_upload_creates_a_project_document_and_same_name_is_a_revision(self):
        from apps.documents.models import Document

        self._upload("plan.pdf")
        doc = Document.objects.get(project=self.project)
        self.assertEqual(doc.original_name, "plan.pdf")
        self.assertEqual(doc.versions.count(), 1)
        self.assertContains(self.client.get(reverse("documents:list")), "plan.pdf")

        self._upload("plan.pdf", b"data v2")
        self.assertEqual(Document.objects.filter(project=self.project).count(), 1)
        self.assertEqual(Document.objects.get(pk=doc.pk).versions.count(), 2)

    def test_internal_project_tasks_are_not_mirrored(self):
        from apps.documents.models import Document
        from apps.pult.services import internal_project

        self.task.project = internal_project(self.user)
        self.task.save()
        self._upload("hr.pdf")
        self.assertFalse(Document.objects.exists())


class TaskBoardQuickPanelTests(TestCase):
    """16.12.2026: «+ Задачи» — tezkor forma yon paneldan chiqadi (Pult API bilan)."""

    def test_board_has_the_quick_panel(self):
        user = User.objects.create_user(email="qp@example.com", password="pw12345!", full_name="QP", role=User.Role.MANAGER)
        self.client.force_login(user)
        page = self.client.get(reverse("tasks:board"))
        self.assertContains(page, "data-quick-open")
        self.assertContains(page, f'data-api="{reverse("pult:api_create")}"')
        self.assertContains(page, 'id="kb-quick"')
