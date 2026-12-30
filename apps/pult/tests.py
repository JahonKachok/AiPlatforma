import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Discipline, User
from apps.documents.models import AuditLog
from apps.finance.models import EmployeeContract, FinancialRecord
from apps.projects.models import Project, ProjectMember
from apps.tasks.models import Task, TaskComment

from .models import (
    CommercialOffer, CommercialRequest, CompositionTemplate, Contract, OfferLibraryItem, OperationInfo, PlanRow,
    ProgressReport, PultSettings, RequestContact, RequestLog, SealImage, TaskWorkflow,
)
from .services import kpi_points, save_workflow, today


class PultTestBase(TestCase):
    def setUp(self):
        self.boss = User.objects.create_user(email="boss@example.com", password="pw12345!", full_name="Boss", role=User.Role.ADMIN)
        self.gip = User.objects.create_user(email="gip@example.com", password="pw12345!", full_name="Gip", role=User.Role.GIP)
        self.worker = User.objects.create_user(email="worker@example.com", password="pw12345!", full_name="Worker", role=User.Role.DESIGNER)
        self.other = User.objects.create_user(email="other@example.com", password="pw12345!", full_name="Other", role=User.Role.DESIGNER)
        self.client_user = User.objects.create_user(email="client@example.com", password="pw12345!", full_name="Client", role=User.Role.CLIENT)
        self.project = Project.objects.create(name="P1", created_by=self.boss)
        for u in (self.gip, self.worker, self.other):
            ProjectMember.objects.create(project=self.project, user=u, can_edit=False)
        self.task = Task.objects.create(title="AR drawings", project=self.project, assignee=self.worker, creator=self.gip, reviewer=self.gip)
        self.wf = self.task.workflow

    def post(self, user, url, body):
        self.client.force_login(user)
        return self.client.post(url, json.dumps(body), content_type="application/json")

    def act(self, user, action, params=None, expect=None):
        url = reverse("pult:api_action", args=[self.wf.number])
        return self.post(user, url, {"action": action, "params": params or {}, "expect_status": expect})

    def refresh(self):
        self.task.refresh_from_db()
        self.wf.refresh_from_db()


class WorkflowRowTests(PultTestBase):
    def test_create_with_object_deadline_and_attachment(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.projects.models import SubObject
        from apps.documents.models import Document

        obj = SubObject.objects.create(project=self.project, name="Block 5")
        self.client.force_login(self.gip)
        body = {"task": "Check plan", "assignee": "Worker", "project": "P1", "flow": "Нестандартная",
                "object": str(obj.pk), "start": "2026-12-20", "deadline": "2026-12-25"}
        response = self.client.post(reverse("pult:api_create"), {
            "task_data": json.dumps(body), "file": SimpleUploadedFile("plan.pdf", b"data", content_type="application/pdf")
        })
        self.assertEqual(response.status_code, 200, response.content)
        task = Task.objects.get(title="Check plan")
        self.assertEqual(task.sub_object, obj)
        self.assertEqual(str(task.deadline), body["deadline"])
        self.assertEqual(task.attachments.count(), 1)
        self.assertTrue(Document.objects.filter(project=self.project, name="plan.pdf").exists())
        from .services import _a_accept, save_workflow
        _a_accept(task, task.workflow, {})
        save_workflow(task, task.workflow)
        task.refresh_from_db()
        self.assertEqual(str(task.deadline), body["deadline"])


    def test_every_platform_task_gets_a_number(self):
        second = Task.objects.create(title="KJ", project=self.project, creator=self.boss)
        self.assertEqual(second.workflow.number, self.wf.number + 1)

    def test_data_endpoint_lists_task_by_number(self):
        self.client.force_login(self.worker)
        data = self.client.get(reverse("pult:api_data")).json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["viewer"]["role"], "Специалист")
        row = next(t for t in data["tasks"] if t["id"] == self.wf.number)
        self.assertEqual(row["assignee"], "Worker")
        self.assertEqual(row["status"], "Новая")
        self.assertFalse(row["canApprove"])

    def test_client_role_has_no_access(self):
        self.client.force_login(self.client_user)
        self.assertEqual(self.client.get(reverse("pult:api_data")).status_code, 403)

    def test_status_moved_on_old_board_is_respected(self):
        Task.objects.filter(pk=self.task.pk).update(status=Task.Status.REVIEW)
        self.client.force_login(self.gip)
        data = self.client.get(reverse("pult:api_data")).json()
        row = next(t for t in data["tasks"] if t["id"] == self.wf.number)
        self.assertEqual(row["status"], "На проверке")
        self.assertFalse(row["canApprove"])


class SectionPageTests(PultTestBase):
    """Pult sahifalari alohida menyuda emas, platforma bo'limlari ichida."""

    def test_sections_live_under_their_menus(self):
        self.client.force_login(self.boss)
        for name, path in (("section_work", "/tasks/my-work/"), ("section_plan", "/projects/schedule/"),
                           ("section_contracts", "/finance/contracts/"), ("section_kpi", "/accounts/users/kpi/"),
                           ("section_home", "/reports/summary/")):
            self.assertEqual(reverse(f"pult:{name}"), path)
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "?embed=1#")

    def test_dashboard_shows_home_widgets_only_to_allowed(self):
        self.client.force_login(self.boss)
        self.assertContains(self.client.get("/"), "?embed=1&amp;dash=1#home")
        for user in (self.gip, self.worker, self.client_user):
            self.client.force_login(user)
            self.assertNotContains(self.client.get("/"), "dash=1")

    def test_dash_mode_marks_the_page(self):
        self.client.force_login(self.boss)
        url = reverse("pult:app")
        self.assertContains(self.client.get(url + "?embed=1&dash=1"), 'class="embed dash"')
        self.assertContains(self.client.get(url + "?embed=1"), 'class="embed"')

    def test_role_without_the_page_is_refused(self):
        self.client.force_login(self.worker)
        self.assertEqual(self.client.get(reverse("pult:section_work")).status_code, 200)
        self.assertEqual(self.client.get(reverse("pult:section_contracts")).status_code, 403)
        self.client.force_login(self.client_user)
        self.assertEqual(self.client.get(reverse("pult:section_work")).status_code, 403)

    def test_viewer_pages_come_from_the_server(self):
        self.client.force_login(self.worker)
        pages = self.client.get(reverse("pult:api_data")).json()["viewer"]["pages"]
        self.assertEqual(pages, ["work", "kanban", "plan", "kpi"])

    def test_menu_shows_only_allowed_tabs(self):
        self.client.force_login(self.worker)
        board = self.client.get(reverse("tasks:board"))
        self.assertContains(board, reverse("pult:section_work"))
        self.assertNotContains(board, reverse("pult:section_tasks"))
        self.assertNotContains(board, "/tasks/gantt/")
        self.assertNotContains(board, 'href="/pult/"')

    def test_old_address_redirects(self):
        self.client.force_login(self.boss)
        self.assertRedirects(self.client.get("/pult/"), reverse("pult:section_work"))

    def test_gantt_tab_is_back(self):
        """«Диаграмма Ганта» — «Задачи» menyusida tab (rahbar va GIP uchun)."""
        self.assertEqual(reverse("pult:section_gantt"), "/tasks/gantt/")
        for user in (self.boss, self.gip):
            self.client.force_login(user)
            self.assertContains(self.client.get(reverse("tasks:board")), 'href="/tasks/gantt/"')
            page = self.client.get("/tasks/gantt/")
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, "?embed=1#gantt")
        self.client.force_login(self.worker)
        self.assertEqual(self.client.get("/tasks/gantt/").status_code, 403)

    def test_operations_page_keeps_finance_tabs(self):
        """«Операции»ga o'tganda Moliyaning o'z tablari yo'qolmaydi."""
        self.client.force_login(self.boss)
        page = self.client.get(reverse("pult:section_money"))
        home = reverse("finance:home")
        for suffix in ("", "?tab=payroll", "?tab=admin_expenses"):
            self.assertContains(page, f'href="{home}{suffix}"')
        self.assertContains(page, f'href="{reverse("pult:section_contracts")}"')
        self.assertContains(page, 'aria-current="page"', count=1)
        # «Движение д/с» olindi (Операции bilan bir xil); tartib: Общее · Операции · Зарплаты · Адм. расходы · Договоры
        self.assertNotContains(page, f'href="{home}?tab=cash_flow"')
        html = page.content.decode()
        order = [f'href="{home}"', f'href="{reverse("pult:section_money")}"', f'href="{home}?tab=payroll"',
                 f'href="{home}?tab=admin_expenses"', f'href="{reverse("pult:section_contracts")}"']
        positions = [html.index(h) for h in order]
        self.assertEqual(positions, sorted(positions))

    def test_finance_page_uses_the_same_tab_order(self):
        self.client.force_login(self.boss)
        html = self.client.get(reverse("finance:home"), {"tab": "payroll"}).content.decode()
        home = reverse("finance:home")
        order = [f'href="{home}"', f'href="{reverse("pult:section_money")}"', f'href="{home}?tab=payroll"',
                 f'href="{home}?tab=admin_expenses"', f'href="{reverse("pult:section_contracts")}"']
        positions = [html.index(h) for h in order]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("?tab=cash_flow", html)

    def test_contracts_page_passes_project_filter_to_pult(self):
        self.client.force_login(self.boss)
        page = self.client.get(reverse("pult:section_contracts"), {"project": "Мой проект"})
        self.assertContains(page, "fproject=%D0%9C%D0%BE%D0%B9%20%D0%BF%D1%80%D0%BE%D0%B5%D0%BA%D1%82")


class ActionTests(PultTestBase):
    def test_approval_admins_only_and_no_self_approval(self):
        from .services import PultError, board_move, run_action
        from .approvals import decision_makers
        from apps.tasks.permissions import can_change_task_status

        manager = User.objects.create_user(email="viewer@example.org", role=User.Role.MANAGER)
        another = User.objects.create_user(email="another@example.org", role=User.Role.ADMIN)
        self.wf.status = "Согласование"
        save_workflow(self.task, self.wf)
        self.assertSetEqual(set(decision_makers(self.task)), {self.boss, another})
        for actor in (manager, self.gip):
            self.assertFalse(can_change_task_status(actor, self.task, Task.Status.APPROVED))
            with self.assertRaises(PultError):
                run_action(actor, self.wf.number, "appr_ok", {})
            with self.assertRaises(PultError):
                board_move(actor, self.task, "closed")
        self.task.assignee = another
        self.task.save()
        with self.assertRaises(PultError):
            run_action(another, self.wf.number, "appr_ok", {})
        run_action(self.boss, self.wf.number, "appr_ok", {})
        self.refresh()
        self.assertEqual(self.wf.stage, "Смета")

    def test_full_cycle_accept_submit_review(self):
        self.wf.days = 5
        save_workflow(self.task, self.wf)
        self.assertEqual(self.act(self.worker, "accept").status_code, 200)
        self.refresh()
        self.assertEqual(self.wf.status, "В работе")
        self.assertEqual(self.task.status, Task.Status.IN_PROGRESS)
        self.assertEqual(self.task.deadline, today() + timedelta(days=5))

        self.assertEqual(self.act(self.worker, "submit", {"src": True}).status_code, 200)
        self.refresh()
        self.assertEqual(self.task.status, Task.Status.REVIEW)
        self.assertEqual(self.wf.done, 1)

        self.assertEqual(self.act(self.gip, "review_ok").status_code, 403)
        self.assertEqual(self.act(self.boss, "review_ok").status_code, 200)
        self.refresh()
        self.assertEqual(self.wf.status, "Принята")
        self.assertEqual(self.task.status, Task.Status.COMPLETED)
        self.assertTrue(ProgressReport.objects.filter(task=self.task, status="Принята").exists())

    def test_assignee_cannot_accept_own_work(self):
        self.wf.status = "На проверке"
        save_workflow(self.task, self.wf)
        response = self.act(self.worker, "review_ok")
        self.assertEqual(response.status_code, 403)
        self.refresh()
        self.assertEqual(self.wf.status, "На проверке")

    def test_other_designer_cannot_act_for_assignee(self):
        self.assertEqual(self.act(self.other, "accept_own", {"days": 3}).status_code, 403)

    def test_action_from_wrong_status_is_rejected(self):
        self.assertEqual(self.act(self.worker, "submit").status_code, 409)

    def test_stale_status_is_rejected(self):
        response = self.act(self.worker, "accept_own", {"days": 3}, expect="В работе")
        self.assertEqual(response.status_code, 409)

    def test_review_back_counts_rework_and_leaves_comment(self):
        self.wf.status = "На проверке"
        self.wf.done = 1
        save_workflow(self.task, self.wf)
        # ТЗ: доработку отмечает только руководитель
        self.assertEqual(self.act(self.gip, "review_back", {"why": "fix axes"}).status_code, 403)
        self.assertEqual(self.act(self.boss, "review_back", {"why": "fix axes"}).status_code, 200)
        self.refresh()
        self.assertEqual(self.wf.status, "На доработке")
        self.assertEqual(self.wf.reworks, 1)
        self.assertEqual(self.task.status, Task.Status.REVISION)
        self.assertTrue(TaskComment.objects.filter(task=self.task, content__contains="fix axes").exists())

    def test_review_back_requires_reason(self):
        self.wf.status = "На проверке"
        save_workflow(self.task, self.wf)
        self.assertEqual(self.act(self.boss, "review_back", {"why": " "}).status_code, 400)

    def test_approval_pause_extends_term(self):
        self.wf.status, self.wf.days = "Согласование", 10
        self.wf.start_date = today() - timedelta(days=5)
        self.wf.approval_since = today() - timedelta(days=3)
        save_workflow(self.task, self.wf)
        self.act(self.boss, "appr_ok")
        self.refresh()
        self.assertEqual(self.wf.days, 13)
        self.assertIsNone(self.wf.approval_since)

    def test_only_boss_can_drag_on_kanban(self):
        self.assertEqual(self.act(self.gip, "move", {"col": "done"}).status_code, 403)
        self.assertEqual(self.act(self.boss, "move", {"col": "done"}).status_code, 200)
        self.refresh()
        self.assertEqual(self.wf.status, "Принята")


class ReportAndCreateTests(PultTestBase):
    def test_daily_report_updates_percent(self):
        self.wf.status, self.wf.start_date, self.wf.days = "В работе", today(), 5
        save_workflow(self.task, self.wf)
        response = self.post(self.worker, reverse("pult:api_report"), {"items": [{"id": self.wf.number, "done": 40}], "note": "walls"})
        self.assertEqual(response.status_code, 200)
        self.refresh()
        self.assertAlmostEqual(self.wf.done, 0.4)
        self.assertTrue(ProgressReport.objects.filter(task=self.task, status="", comment="Отчёт: walls").exists())

    def test_report_for_someone_elses_task_is_rejected(self):
        self.wf.status = "В работе"
        save_workflow(self.task, self.wf)
        response = self.post(self.other, reverse("pult:api_report"), {"items": [{"id": self.wf.number, "done": 40}]})
        self.assertEqual(response.status_code, 403)

    def test_gip_creates_task_with_term(self):
        response = self.post(self.gip, reverse("pult:api_create"), {"task": "KJ", "assignee": "Worker", "project": "P1", "days": 4})
        self.assertEqual(response.status_code, 200)
        wf = TaskWorkflow.objects.get(number=response.json()["id"])
        # Muddat bo'lsa ham ijrochi qabul qilguncha «Новая»; qabul qilgach — «В работе».
        self.assertEqual((wf.status, wf.days), ("Новая", 4))
        self.assertEqual(wf.task.creator, self.gip)
        url = reverse("pult:api_action", args=[wf.number])
        self.assertEqual(self.post(self.worker, url, {"action": "accept", "params": {}, "expect_status": "Новая"}).status_code, 200)
        wf.refresh_from_db()
        self.assertEqual((wf.status, wf.start_date), ("В работе", today()))
        self.assertEqual(Task.objects.get(pk=wf.task_id).deadline, today() + timedelta(days=4))

    def test_boss_may_still_start_task_explicitly(self):
        response = self.post(self.gip, reverse("pult:api_create"), {"task": "KJ", "assignee": "Worker", "project": "P1", "days": 4, "status": "В работе"})
        wf = TaskWorkflow.objects.get(number=response.json()["id"])
        self.assertEqual(wf.status, "В работе")
        self.assertEqual(wf.task.deadline, today() + timedelta(days=4))

    def test_designer_cannot_create_project_task(self):
        response = self.post(self.worker, reverse("pult:api_create"), {"task": "x", "assignee": "Other", "project": "P1", "flow": "Проект"})
        self.assertEqual(response.status_code, 403)

    def test_nonstd_task_without_project_goes_to_internal_project(self):
        response = self.post(self.boss, reverse("pult:api_create"), {"task": "Order paper", "assignee": "Other", "project": "GASTEC", "flow": "Нестандартная", "dept": "Админ"})
        self.assertEqual(response.status_code, 200)
        wf = TaskWorkflow.objects.get(number=response.json()["id"])
        self.assertEqual(wf.task.project, PultSettings.load().internal_project)
        self.assertEqual(wf.dept, "Админ")

    def test_edit_requires_manage_right(self):
        url = reverse("pult:api_edit", args=[self.wf.number])
        body = {"task": "renamed", "assignee": "Worker", "project": "P1", "status": "Принята"}
        self.assertEqual(self.post(self.other, url, body).status_code, 403)
        self.assertEqual(self.post(self.boss, url, body).status_code, 200)
        self.refresh()
        self.assertEqual(self.task.title, "renamed")
        self.assertEqual(self.wf.finished_at, today())


class KpiTests(TestCase):
    def test_points(self):
        s = PultSettings()
        self.assertEqual(kpi_points(-1, 0, 0, s), 5)   # early + clean
        self.assertEqual(kpi_points(0, 1, 0, s), 0)    # on time, one rework
        self.assertEqual(kpi_points(5, 3, 10, s), -9)  # late big, quality floor, missed cap


class PlanTests(PultTestBase):
    def plan_url(self):
        return reverse("pult:api_plan")

    def state(self, user):
        self.client.force_login(user)
        return self.client.get(self.plan_url()).json()

    def row(self, rid, **kw):
        base = {"id": rid, "project": "P1", "wbs": str(rid), "code": "АР", "name": "Архитектура", "kind": "Раздел", "dur": 10, "inPlan": "Да"}
        base.update(kw)
        return base

    def test_object_from_composition_appears_on_project_page(self):
        from apps.projects.models import SubObject, SubObjectDiscipline

        state = self.state(self.gip)
        rows = [self.row(1, wbs="1", code="BL01", name="Корпус 1", kind="Объект", dur=None),
                self.row(2, wbs="1.1", code="АР", name="Архитектура", owner="Worker")]
        self.assertEqual(self.post(self.gip, self.plan_url(), {"rows": rows, "version": state["version"]}).status_code, 200)
        sub = SubObject.objects.get(project=self.project)
        self.assertEqual(sub.name, "Корпус 1")
        link = SubObjectDiscipline.objects.get(sub_object=sub)
        self.assertEqual((link.discipline.code, link.assignee), (PlanRow.objects.get(pk=2).code, self.worker))
        self.assertEqual(PlanRow.objects.get(pk=1).source_key, f"so:{sub.pk}")
        # rename in the composition renames the object; nothing is duplicated
        state = self.state(self.gip)
        rows[0]["name"] = "Корпус А"
        self.assertEqual(self.post(self.gip, self.plan_url(), {"rows": rows, "version": state["version"]}).status_code, 200)
        self.assertEqual(list(SubObject.objects.filter(project=self.project).values_list("name", flat=True)), ["Корпус А"])
        self.assertEqual(SubObjectDiscipline.objects.filter(sub_object=sub).count(), 1)

    def test_gip_saves_plan_and_version_moves(self):
        state = self.state(self.gip)
        response = self.post(self.gip, self.plan_url(), {"rows": [self.row(state["nextId"])], "version": state["version"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PlanRow.objects.get().name, "Архитектура")
        self.assertEqual(self.state(self.gip)["version"], state["version"] + 1)

    def test_stale_version_is_rejected(self):
        state = self.state(self.gip)
        response = self.post(self.gip, self.plan_url(), {"rows": [self.row(1)], "version": state["version"] + 5})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(PlanRow.objects.exists())

    def test_designer_cannot_change_plan(self):
        state = self.state(self.worker)
        response = self.post(self.worker, self.plan_url(), {"rows": [self.row(1)], "version": state["version"]})
        self.assertEqual(response.status_code, 403)

    def test_rows_of_unseen_projects_survive(self):
        hidden = Project.objects.create(name="Hidden", created_by=self.boss)
        PlanRow.objects.create(id=50, project=hidden, name="secret")
        state = self.state(self.gip)
        self.post(self.gip, self.plan_url(), {"rows": [], "version": state["version"]})
        self.assertTrue(PlanRow.objects.filter(pk=50).exists())

    def test_sync_issues_assigned_tasks_and_links_them(self):
        PlanRow.objects.create(id=7, project=self.project, wbs="1.1", code="АР", name="Архитектура", kind="Раздел", owner="Worker")
        body = {"project": "P1", "taskNew": [{"id": 999, "assignee": "Worker", "task": "АР — Архитектура", "days": 6, "section": 7, "comment": "Из состава проекта"}],
                "sec": [[7, {"task": 999}]]}
        response = self.post(self.gip, reverse("pult:api_sync"), body)
        self.assertEqual(response.status_code, 200)
        wf = TaskWorkflow.objects.get(section=7)
        self.assertEqual(wf.status, "Новая")
        self.assertEqual(wf.flow, "Проект")
        self.assertEqual(PlanRow.objects.get(pk=7).task, wf.number)

    def test_sync_rejects_section_of_other_project(self):
        other = Project.objects.create(name="P2", created_by=self.boss)
        PlanRow.objects.create(id=8, project=other, name="x")
        body = {"project": "P1", "taskNew": [{"id": 1, "assignee": "Worker", "task": "x", "section": 8}]}
        self.assertEqual(self.post(self.gip, reverse("pult:api_sync"), body).status_code, 400)

    def test_task_section_must_belong_to_project(self):
        other = Project.objects.create(name="P2", created_by=self.boss)
        PlanRow.objects.create(id=9, project=other, name="x")
        body = {"task": "x", "assignee": "Worker", "project": "P1", "section": 9, "flow": "Проект"}
        self.assertEqual(self.post(self.gip, reverse("pult:api_create"), body).status_code, 400)

    def test_gip_adds_discipline(self):
        response = self.post(self.gip, reverse("pult:api_discipline"), {"code": "гсн", "name": "Газоснабжение", "dur": 12})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Discipline.objects.get(code="ГСН").pult_config.duration, 12)

    def test_default_composition_template_is_seeded(self):
        self.client.force_login(self.gip)
        tpls = self.client.get(reverse("pult:api_data")).json()["compTemplates"]
        self.assertEqual(len(tpls), 1)
        items = {it["wbs"]: it for it in tpls[0]["items"]}
        self.assertEqual(items["3.2"]["preds"], "2.2ОН-5; 3.1НН+5")

    def test_gip_edits_composition_template(self):
        url = reverse("pult:api_comp_template")
        items = [
            {"wbs": "2", "name": "Этап", "kind": "Этап"},
            {"wbs": "1", "name": "Старт", "kind": "Веха"},
            {"wbs": "2.1", "code": "ар", "name": "Архитектура", "kind": "Раздел", "dur": 7, "preds": "1 ; 1нн+2"},
        ]
        response = self.post(self.gip, url, {"name": "Жилой дом", "items": items})
        self.assertEqual(response.status_code, 200, response.content)
        tpl = CompositionTemplate.objects.get(name="Жилой дом")
        self.assertEqual([it["wbs"] for it in tpl.items], ["1", "2", "2.1"])
        self.assertEqual(tpl.items[2]["preds"], "1; 1НН+2")
        self.assertEqual(tpl.items[2]["code"], "АР")
        self.assertIsNone(tpl.items[1]["dur"])
        # link to a missing row is refused
        bad = items[:2] + [{**items[2], "preds": "9"}]
        self.assertEqual(self.post(self.gip, url, {"id": tpl.pk, "name": "Жилой дом", "items": bad}).status_code, 400)
        # workers cannot edit, GIP can delete
        self.assertEqual(self.post(self.worker, url, {"id": tpl.pk, "delete": True}).status_code, 403)
        self.assertEqual(self.post(self.gip, url, {"id": tpl.pk, "delete": True}).status_code, 200)
        self.assertFalse(CompositionTemplate.objects.filter(name="Жилой дом").exists())

    def test_discipline_from_users_page_shows_in_composition(self):
        self.client.force_login(self.boss)
        self.client.post(reverse("accounts:discipline_create"), {"code": "ГСН", "name": "Газоснабжение"})
        cfg = Discipline.objects.get(code="ГСН").pult_config
        self.assertEqual(cfg.latin_code, "GSN")
        data = self.client.get(reverse("pult:api_data")).json()
        self.assertIn("ГСН", [d["code"] for d in data["disc"]])

    def test_composition_section_becomes_discipline(self):
        state = self.state(self.gip)
        rows = [self.row(1, code="ИД", name="ИД. Сбор исходных данных")]
        self.assertEqual(self.post(self.gip, self.plan_url(), {"rows": rows, "version": state["version"]}).status_code, 200)
        d = Discipline.objects.get(code="ИД")
        self.assertEqual(d.name, "Сбор исходных данных")
        self.assertEqual(d.pult_config.latin_code, "ID")

    def test_discipline_used_in_composition_cannot_be_deleted(self):
        d = Discipline.objects.create(code="ТХ", name="Технология")
        PlanRow.objects.create(id=3, project=self.project, wbs="1.1", code="ТХ", name="Технология", kind="Раздел")
        self.client.force_login(self.boss)
        self.client.post(reverse("accounts:discipline_delete", args=[d.pk]))
        self.assertTrue(Discipline.objects.filter(pk=d.pk).exists())


class FinanceTests(PultTestBase):
    def test_finance_is_hidden_from_designer(self):
        self.client.force_login(self.worker)
        data = self.client.get(reverse("pult:api_data")).json()
        self.assertFalse(data["features"]["finance"])
        self.assertNotIn("ops", data)
        response = self.post(self.worker, reverse("pult:api_ops"), {"rows": [{"date": "2026-10-01", "project": "P1", "uzs": 5}]})
        self.assertEqual(response.status_code, 403)

    def test_contract_payment_updates_employee_contract(self):
        body = {"project": "P1", "conNew": [{"id": "Д-001", "name": "Worker", "section": "АР", "cur": "USD", "amount": 500, "note": ""}]}
        self.assertEqual(self.post(self.boss, reverse("pult:api_sync"), body).status_code, 200)
        contract = Contract.objects.get(code="Д-001")
        self.assertEqual(contract.user, self.worker)

        row = {"date": "2026-10-01", "project": "P1", "who": "Worker", "cat": "Оплата исполнителю", "usd": -200,
               "method": "Наличные", "contract": "Д-001", "offset": 200, "note": "аванс"}
        self.assertEqual(self.post(self.boss, reverse("pult:api_ops"), {"rows": [row]}).status_code, 200)
        record = FinancialRecord.objects.get(pult_info__contract=contract)
        self.assertEqual((record.type, record.amount, record.currency, record.account), ("expense", 200, "USD", "usd_cash"))
        ec = EmployeeContract.objects.get(pk=contract.employee_contract_id)
        self.assertEqual((ec.amount, ec.paid), (500, 200))

        self.client.force_login(self.boss)
        data = self.client.get(reverse("pult:api_data")).json()
        c = next(x for x in data["contracts"] if x["id"] == "Д-001")
        self.assertEqual(c["rest"], 300)
        self.assertEqual(data["home"]["usd"], -200)

    def test_conversion_writes_two_records(self):
        row = {"date": "2026-10-01", "project": "P1", "who": "Банк", "cat": "Конвертация", "uzs": 12700000, "usd": -1000, "method": "Перечисление"}
        self.post(self.boss, reverse("pult:api_ops"), {"rows": [row]})
        self.assertEqual(FinancialRecord.objects.count(), 2)
        self.assertEqual(OperationInfo.objects.count(), 2)

    def test_records_from_finance_page_get_numbers(self):
        record = FinancialRecord.objects.create(project=self.project, type="income", amount=10, date=today(), created_by=self.boss)
        self.assertTrue(OperationInfo.objects.filter(record=record).exists())

class PlatformImportTests(PultTestBase):
    def test_objects_and_disciplines_are_imported_once(self):
        from apps.projects.models import SubObject, SubObjectDiscipline
        ar, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Arxitektura"})
        office = SubObject.objects.create(project=self.project, name="Офис")
        block = SubObject.objects.create(project=self.project, name="Блок А", parent=office)
        SubObjectDiscipline.objects.create(sub_object=block, discipline=ar, assignee=self.worker)
        url = reverse("pult:api_plan_import")

        first = self.post(self.gip, url, {"project": "P1"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["added"], {"objects": 1, "sections": 1, "owners": 0})
        obj = PlanRow.objects.get(kind="Объект")
        self.assertEqual(obj.name, "Офис · Блок А")
        section = PlanRow.objects.get(kind="Раздел")
        self.assertEqual((section.wbs, section.code, section.owner, section.in_plan), (obj.wbs + ".1", "AR", "Worker", "Нет"))

        again = self.post(self.gip, url, {"project": "P1"})
        self.assertEqual(again.json()["added"], {"objects": 0, "sections": 0, "owners": 0})
        self.assertEqual(PlanRow.objects.count(), 2)

    def test_designer_cannot_import(self):
        self.assertEqual(self.post(self.worker, reverse("pult:api_plan_import"), {"project": "P1"}).status_code, 403)

class ReminderTests(PultTestBase):
    def test_paused_task_not_counted_as_overdue(self):
        from .tasks import task_summary
        self.wf.status = "Согласование"
        self.wf.start_date = self.day - timedelta(days=8)
        self.wf.days = 3
        save_workflow(self.task, self.wf)
        text = task_summary(self.day, evening=True)
        self.assertIn("kelishuvda 1", text)
        self.assertIn("kechikkan 0", text)
        self.wf.status = "В работе"
        save_workflow(self.task, self.wf)
        text = task_summary(self.day, evening=True)
        self.assertIn("5 kun kechikdi", text)
        self.assertIn("hisobot kiritilmagan 1", text)

    def setUp(self):
        super().setUp()
        from datetime import date
        from unittest import mock

        # Eslatmalar faqat ish kunida ketadi — testni hafta kuniga bog'lab qo'ymaymiz.
        patcher = mock.patch("apps.pult.tasks.today", return_value=date(2026, 10, 28))  # chorshanba
        patcher.start()
        self.addCleanup(patcher.stop)
        self.day = date(2026, 10, 28)

    def test_report_reminder_goes_to_assignee_without_report_once(self):
        from apps.notifications.models import Notification

        from .tasks import REPORT_TITLE, remind_daily_reports
        self.wf.status, self.wf.start_date, self.wf.days = "В работе", self.day - timedelta(days=2), 10
        save_workflow(self.task, self.wf)
        self.assertEqual(remind_daily_reports(), 1)
        self.assertEqual(remind_daily_reports(), 0)  # bir kunda bitta xabar
        self.assertEqual(Notification.objects.filter(user=self.worker, title=REPORT_TITLE).count(), 1)

    def test_no_reminder_after_report(self):
        from .tasks import remind_daily_reports
        self.wf.status, self.wf.start_date = "В работе", self.day - timedelta(days=2)
        save_workflow(self.task, self.wf)
        ProgressReport.objects.create(task=self.task, author=self.worker, date=self.day, done=0.3, comment="Отчёт")
        self.assertEqual(remind_daily_reports(), 0)

    def test_digest_reaches_admin_not_assignee(self):
        from apps.notifications.models import Notification

        from .tasks import DIGEST_TITLE, digest_pending_decisions
        manager = User.objects.create_user(email="readonly@example.test", role=User.Role.MANAGER)
        self.wf.status = "На проверке"
        save_workflow(self.task, self.wf)
        digest_pending_decisions()
        digest_pending_decisions()
        self.assertEqual(Notification.objects.filter(user=self.boss, title=DIGEST_TITLE).count(), 1)
        self.assertFalse(Notification.objects.filter(user=manager, title=DIGEST_TITLE).exists())
        self.assertFalse(Notification.objects.filter(user=self.worker, title=DIGEST_TITLE).exists())

class CipherRuleTests(PultTestBase):
    """Shifr: ИСПОЛНИТЕЛЬ_ЗАКАЗЧИК_ДОГОВОР_ОБЪЕКТ_ДИСЦИПЛИНА_№ (GTP_MIM_D125_OF_AR_001)."""

    def save(self, user, **kw):
        body = {"project": "P1", "prefix": "GTP", "client": "MIM", "code": "D125", "digits": 3, **kw}
        return self.post(user, reverse("pult:api_cipher"), body)

    def test_gip_saves_six_part_rule(self):
        response = self.save(self.gip, prefix=" gtp ", client="m im", digits=4)
        self.assertEqual(response.status_code, 200, response.content)
        rule = self.project.pult_cipher
        self.assertEqual((rule.prefix, rule.client, rule.code, rule.digits, rule.stage), ("GTP", "MIM", "D125", 4, ""))
        self.assertEqual(str(rule), "GTP_MIM_D125")

    def test_customer_code_is_required(self):
        response = self.save(self.gip, client="")
        self.assertEqual(response.status_code, 400)
        self.assertIn("заказчика", response.json()["error"])

    def test_rule_reaches_the_browser_with_customer_code(self):
        self.save(self.gip)
        self.client.force_login(self.gip)
        ciphers = self.client.get(reverse("pult:api_data")).json()["ciphers"]
        self.assertEqual(ciphers, [{"project": "P1", "prefix": "GTP", "client": "MIM", "code": "D125", "digits": 3, "common": "ZZ01"}])

    def test_designer_cannot_change_rule(self):
        self.assertEqual(self.save(self.worker).status_code, 403)


class UnifiedBoardTests(PultTestBase):
    """«Канбан разделов» «Задачи» doskasiga qo'shildi: bitta ustunlar ketma-ketligi."""

    COLUMNS = ["draft", "new", "work", "appr", "smeta", "form", "print", "closed"]

    def make_section_task(self, status="Черновик", section=7):
        PlanRow.objects.get_or_create(id=section, defaults={
            "project": self.project, "wbs": "1.1", "code": "AR", "name": "Архитектура", "kind": "Раздел", "owner": "Worker"})
        task = Task.objects.create(title="AR — Архитектура", project=self.project, assignee=self.worker, creator=self.gip)
        wf = task.workflow
        wf.status, wf.flow, wf.stage, wf.section = status, "Проект", "Проектирование", section
        save_workflow(task, wf)
        return task, wf

    def move(self, user, task, column):
        self.client.force_login(user)
        return self.client.post(reverse("tasks:board_move", args=[task.pk]), {"column": column})

    def test_section_kanban_tab_is_gone_and_redirects(self):
        self.client.force_login(self.boss)
        board = self.client.get(reverse("tasks:board"))
        self.assertNotContains(board, 'href="/tasks/sections/"')
        self.assertRedirects(self.client.get("/tasks/sections/"), "/tasks/?kind=project", fetch_redirect_response=False)

    def test_board_shows_stage_columns_in_order(self):
        self.client.force_login(self.boss)
        html = self.client.get(reverse("tasks:board")).content.decode()
        positions = [html.index(f'data-kanban-column="{c}"') for c in self.COLUMNS]
        self.assertEqual(positions, sorted(positions))

    def test_project_and_nonstandard_filter(self):
        task, _wf = self.make_section_task()
        self.client.force_login(self.boss)
        project = self.client.get(reverse("tasks:board") + "?kind=project").content.decode()
        other = self.client.get(reverse("tasks:board") + "?kind=other").content.decode()
        self.assertIn(str(task.pk), project)
        self.assertNotIn(str(self.task.pk), project)
        self.assertIn(str(self.task.pk), other)
        self.assertNotIn(str(task.pk), other)

    def test_card_moves_through_every_column(self):
        task, wf = self.make_section_task()
        expected = {"new": ("Новая", "Проектирование"), "work": ("В работе", "Проектирование"),
                    "appr": ("Согласование", "Проектирование"), "smeta": ("В работе", "Смета"),
                    "form": ("В работе", "Оформление"), "print": ("В работе", "Печать"),
                    "closed": ("Принята", "Печать"), "draft": ("Черновик", "Проектирование")}
        for column, (status, stage) in expected.items():
            response = self.move(self.boss, task, column)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()["column"], column)
            wf.refresh_from_db()
            self.assertEqual((wf.status, wf.stage), (status, stage), column)
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.NEW)  # platforma holati ham sinxron

    def test_stage_columns_need_a_section(self):
        self.assertEqual(self.move(self.boss, self.task, "smeta").status_code, 400)

    def test_gip_moves_designer_does_not(self):
        self.assertEqual(self.move(self.gip, self.task, "work").status_code, 200)
        self.assertEqual(self.move(self.worker, self.task, "closed").status_code, 403)
        self.refresh()
        self.assertEqual(self.wf.status, "В работе")

    def test_board_delete_button(self):
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse("tasks:board")), reverse("tasks:delete", args=[self.task.pk]))
        response = self.client.post(reverse("tasks:delete", args=[self.task.pk]), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.json(), {"ok": True})
        self.assertFalse(Task.objects.filter(pk=self.task.pk).exists())


class DeleteTaskTests(PultTestBase):
    def test_creator_deletes_and_composition_link_is_cleared(self):
        PlanRow.objects.create(id=7, project=self.project, wbs="1.1", code="AR", kind="Раздел", task=self.wf.number)
        response = self.post(self.gip, reverse("pult:api_delete", args=[self.wf.number]), {})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Task.objects.filter(pk=self.task.pk).exists())
        self.assertIsNone(PlanRow.objects.get(pk=7).task)

    def test_assignee_cannot_delete(self):
        self.assertEqual(self.post(self.worker, reverse("pult:api_delete", args=[self.wf.number]), {}).status_code, 403)
        self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())

    def test_payload_says_who_can_delete(self):
        for user, can in ((self.gip, True), (self.worker, False)):
            self.client.force_login(user)
            row = next(t for t in self.client.get(reverse("pult:api_data")).json()["tasks"] if t["id"] == self.wf.number)
            self.assertEqual(row["canDelete"], can)


class SectionTaskSyncTests(PultTestBase):
    """Bitta bo'limga bitta vazifa: Состав'dan tushgan qoralama va «+ Задача» — bir obyekt."""

    def setUp(self):
        super().setUp()
        PlanRow.objects.create(id=7, project=self.project, wbs="1.1", code="AR", name="Архитектура", kind="Раздел", owner="Worker")

    def sync(self):
        body = {"project": "P1", "taskNew": [{"id": 999, "assignee": "Worker", "task": "AR — Архитектура", "section": 7}],
                "sec": [[7, {"task": 999}]]}
        return self.post(self.gip, reverse("pult:api_sync"), body)

    def create(self, **kw):
        body = {"task": "Фасады", "assignee": "Worker", "project": "P1", "section": 7, "flow": "Проект", **kw}
        return self.post(self.gip, reverse("pult:api_create"), body)

    def test_new_task_fills_the_draft_instead_of_duplicating(self):
        self.sync()
        draft = TaskWorkflow.objects.get(section=7)
        response = self.create(days=5)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["id"], draft.number)
        self.assertEqual(TaskWorkflow.objects.filter(section=7).count(), 1)
        draft.refresh_from_db()
        self.assertEqual((draft.status, draft.days, draft.task.title), ("Новая", 5, "Фасады"))

    def test_sync_does_not_duplicate_task_created_in_tasks(self):
        number = self.create().json()["id"]
        self.assertEqual(PlanRow.objects.get(pk=7).task, number)  # Состав'da ham ko'rinadi
        self.sync()
        self.assertEqual(TaskWorkflow.objects.filter(section=7).count(), 1)
        self.assertEqual(PlanRow.objects.get(pk=7).task, number)

    def test_task_in_progress_is_not_duplicated(self):
        self.create(days=3, status="В работе")
        response = self.create()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(TaskWorkflow.objects.filter(section=7).count(), 1)

    def test_section_of_another_employee_is_refused(self):
        response = self.create(assignee="Other")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Worker", response.json()["error"])
        self.assertFalse(TaskWorkflow.objects.filter(section=7).exists())

    def test_project_task_needs_a_section(self):
        self.assertEqual(self.create(section=None).status_code, 400)

    def test_nonstandard_task_stays_out_of_composition(self):
        response = self.post(self.gip, reverse("pult:api_create"), {"task": "Купить бумагу", "assignee": "Other", "project": "", "flow": "Нестандартная"})
        self.assertEqual(response.status_code, 200)
        wf = TaskWorkflow.objects.get(number=response.json()["id"])
        self.assertEqual((wf.flow, wf.section), ("Нестандартная", None))
        self.assertIsNone(PlanRow.objects.get(pk=7).task)


class CompositionCleanupTests(PultTestBase):
    """Состав'dan o'chirilgan / ijrochisi olingan bo'lim qoralamasi «Черновик»da qolmaydi."""

    def save(self, rows):
        self.client.force_login(self.gip)
        version = self.client.get(reverse("pult:api_plan")).json()["version"]
        response = self.post(self.gip, reverse("pult:api_plan"), {"rows": rows, "version": version})
        self.assertEqual(response.status_code, 200, response.content)

    def row(self, rid, **kw):
        return {"id": rid, "project": "P1", "wbs": f"1.{rid}", "code": "AR", "name": "Архитектура", "kind": "Раздел", "owner": "Worker", **kw}

    def draft(self, section):
        body = {"project": "P1", "flow": "Проект", "assignee": "Worker", "task": "x",
                "section": section, "status": "Черновик"}
        self.post(self.gip, reverse("pult:api_create"), body)
        return TaskWorkflow.objects.get(section=section)

    def test_removed_section_drops_its_draft(self):
        self.save([self.row(1), self.row(2)])
        wf = self.draft(1)
        self.save([self.row(2)])
        self.assertFalse(Task.objects.filter(pk=wf.task_id).exists())

    def test_unassigned_section_drops_its_draft(self):
        self.save([self.row(1)])
        wf = self.draft(1)
        self.save([self.row(1, owner="")])
        self.assertFalse(Task.objects.filter(pk=wf.task_id).exists())

    def test_issued_task_is_kept(self):
        self.save([self.row(1)])
        wf = self.draft(1)
        wf.status = "Новая"
        wf.save()
        self.save([])
        self.assertTrue(Task.objects.filter(pk=wf.task_id).exists())


class DisciplineSourceTests(PultTestBase):
    """Fanlar bitta manbadan (DB): «АР» (kirill) va «AR» (lotin) — bitta fan."""

    def test_cyrillic_section_code_maps_to_latin_discipline(self):
        self.assertTrue(Discipline.objects.filter(code="AR").exists())
        self.client.force_login(self.gip)
        version = self.client.get(reverse("pult:api_plan")).json()["version"]
        row = {"id": 1, "project": "P1", "wbs": "1.1", "code": "АР", "name": "Архитектура", "kind": "Раздел"}
        self.post(self.gip, reverse("pult:api_plan"), {"rows": [row], "version": version})
        self.assertEqual(PlanRow.objects.get(pk=1).code, "AR")
        self.assertFalse(Discipline.objects.filter(code="АР").exists())

    def test_users_page_rejects_cyrillic_duplicate(self):
        self.client.force_login(self.boss)
        self.client.post(reverse("accounts:discipline_create"), {"code": "АР", "name": "Архитектура"})
        self.assertFalse(Discipline.objects.filter(code="АР").exists())

    def test_latin_code_setting_links_other_spelling(self):
        from .plan import canonical_code

        cfg = Discipline.objects.get(code="KR").pult_config
        cfg.latin_code = "KJ"
        cfg.save()
        self.assertEqual(canonical_code("КЖ"), "KR")
        self.assertEqual(canonical_code("кр"), "KR")
        self.assertEqual(canonical_code("ГСН"), "ГСН")


class InquiryTests(PultTestBase):
    """«Запросы»: reyestr, kontaktlar, ТКП, Excel'dan ko'chirish, imzo va muhr."""

    def setUp(self):
        super().setUp()
        self.boss.role = User.Role.MANAGER
        self.boss.save()
        self.admin = User.objects.create_user(email="adm@example.com", password="pw12345!", full_name="Adm", role=User.Role.ADMIN)

    def save(self, user=None, **body):
        body.setdefault("set", {"short": "ХВП", "status": "Новый"})
        return self.post(user or self.boss, reverse("pult:api_requests"), body)

    def offer(self, request_no, **data):
        base = {"pay": "100% аванс", "no": "261125-1", "date": "2026-11-25", "vatRate": 12, "vatMode": "with", "cur": "сум",
                "items": [{"text": "РП", "price": 1000, "on": True}, {"text": "ТЭО", "price": 500, "on": False}]}
        version = CommercialRequest.objects.filter(number=request_no).values_list("version", flat=True).first()
        return self.post(self.admin, reverse("pult:api_offer_save", args=[request_no]), {
            "version": version, "data": {**base, **data}, "text": "1 120 сум"})

    def png(self, name="a.png", fmt="PNG"):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (4, 4)).save(buf, fmt)
        return SimpleUploadedFile(name, buf.getvalue())

    # --- ruxsat
    def test_only_boss_sees_section_and_data(self):
        self.save()
        for user, code in ((self.boss, 200), (self.gip, 403), (self.worker, 403), (self.client_user, 403)):
            self.client.force_login(user)
            self.assertEqual(self.client.get("/inquiries/").status_code, code, user)
        self.client.force_login(self.gip)
        data = self.client.get(reverse("pult:api_data")).json()
        self.assertNotIn("reqs", data)
        self.assertNotIn("tkplib", data)
        self.assertEqual(self.save(user=self.gip).status_code, 403)
        self.assertEqual(self.client.post(reverse("pult:api_request_import")).status_code, 403)

    def test_sidebar_link_only_for_allowed(self):
        self.client.force_login(self.boss)
        self.assertContains(self.client.get("/tasks/"), 'href="/inquiries/"')
        self.client.force_login(self.worker)
        self.assertNotContains(self.client.get("/tasks/"), 'href="/inquiries/"')

    # --- kartochka
    def test_create_number_contacts_and_log(self):
        r = self.save(contacts=[{"name": "Али", "phone": "+998"}, {"name": "", "phone": ""}])
        self.assertEqual(r.json()["no"], "R001")
        self.assertEqual(self.save().json()["no"], "R002")
        data = self.client.get(reverse("pult:api_data")).json()
        self.assertEqual([c["name"] for c in data["rcont"]], ["Али"])
        self.assertIn("Запрос создан", [x["text"] for x in data["rlog"]])

    def test_update_contacts_and_stale_version(self):
        self.save(contacts=[{"name": "Али", "phone": "1"}, {"name": "Вали", "phone": "2"}])
        keep = RequestContact.objects.get(name="Али")
        r = self.save(no="R001", version=1, set={"short": "X", "status": "Переговоры"}, contacts=[{"id": keep.pk, "name": "Али 2"}])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(list(RequestContact.objects.values_list("pk", "name")), [(keep.pk, "Али 2")])
        self.assertTrue(RequestLog.objects.filter(text="Статус: Новый → Переговоры").exists())
        self.assertEqual(self.save(no="R001", version=1).status_code, 409)

    def test_bad_input_is_refused(self):
        for bad in ({"short": ""}, {"short": "a", "status": "Нет такого"}, {"short": "a", "folder": "javascript:alert(1)"},
                    {"short": "a", "due": "2026-99-99"}, {"short": "a", "project": "yo'q"}):
            self.assertEqual(self.save(set=bad).status_code, 400, bad)
        self.assertFalse(CommercialRequest.objects.exists())

    # --- ТКП
    def test_tkp_draft_uses_catalog_without_publishing(self):
        from unittest.mock import patch
        from apps.ai_agents import tkp

        self.save(set={"short": "Site", "specification": "1. Газопровод\nСъёмка"})
        OfferLibraryItem.objects.create(section="Позиция", text="Газопровод", value="1000", days=3)
        url = reverse("pult:api_tkp_draft", args=["R001"])
        draft = self.post(self.boss, url, {}).json()["draft"]
        self.assertEqual((draft["net"], draft["vat"], draft["total"]), (1000, 120, 1120))
        self.assertIsNone(draft["items"][1]["price"])
        self.assertTrue(draft["questions"] and draft["warnings"])
        self.assertEqual(self.offer("R001", items=draft["items"]).status_code, 400)
        self.assertIn("1,120 UZS", tkp.report(self.boss, "TKP R001"))
        with patch.object(tkp.services, "is_configured", return_value=True), \
                patch.object(tkp.services, "rate_limited", return_value=False), \
                patch.object(tkp.services, "ask_json", return_value={
                    "works": ["Газопровод", "Выдумано"], "questions": [], "price": 1}):
            result = tkp.draft(self.boss, "R001", True)
            self.assertEqual([x["price"] for x in result["items"]], [1000])
        self.assertFalse(CommercialOffer.objects.exists())

    def test_tkp_approval_and_handoff(self):
        from apps.ai_agents.models import AgentAssignment
        from apps.ai_agents.tkp import report

        version = self.save().json()["version"]
        url = reverse("pult:api_offer_save", args=["R001"])
        self.assertEqual(self.post(self.boss, url, {}).status_code, 403)
        self.assertEqual(self.offer("R001", pay="80% + 30%").status_code, 400)
        self.assertEqual(self.offer("R001", termFrom=4, termTo=2).status_code, 400)
        self.assertEqual(self.offer("R001", pay="").status_code, 400)
        self.assertEqual(self.post(self.admin, url, {"version": version + 1, "data": {
            "no": "11", "pay": "100%", "manual": 1}}).status_code, 409)
        version = self.offer("R001").json()["version"]
        self.assertEqual(self.save(no="R001", version=version, set={"status": "Выигран"}).status_code, 403)
        for status in ("ТКП отправлено", "Выигран", "Выигран"):
            version = self.save(self.admin, no="R001", version=version, set={"status": status}).json()["version"]
        self.assertCountEqual(AgentAssignment.objects.values_list("agent", flat=True), ["secretary", "composition"])
        self.assertIn("РП", report(self.admin, "R001", composition=True))

    def test_tkp_reminders_once_per_deadline(self):
        from unittest.mock import patch
        from apps.ai_agents import tkp

        day = today()
        self.save(set={"short": "Site", "due": (day + timedelta(days=3)).isoformat()})
        with patch.object(tkp, "notify_user") as notify, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual([tkp.remind(day + timedelta(days=n)) for n in (0, 0, 1, 2, 2)], [1, 0, 0, 1, 0])
        self.assertEqual(notify.call_count, 2)
        self.assertEqual(notify.call_args.args[0], self.admin)

    def test_offer_totals_versions_and_status(self):
        self.save()
        r = self.offer("R001", items=[{"text": "РП", "price": 1000, "on": True}, {"price": 99, "on": False}])
        self.assertEqual(r.json()["ver"], 1)
        self.assertEqual(self.offer("R001").json()["ver"], 2)
        req = CommercialRequest.objects.get()
        self.assertEqual((req.status, req.amount, req.offer_no, req.vat), ("Готовим ТКП", 1120, "261125-1", "с НДС"))
        pk = CommercialOffer.objects.first().pk
        self.assertEqual(self.client.get(reverse("pult:api_offer", args=[pk])).json()["data"]["no"], "261125-1")
        # ikkinchi raqam — ТКП-2 bo'lib yoziladi
        self.offer("R001", no="261125-2", vatMode="without")
        req.refresh_from_db()
        self.assertEqual((req.offer_no, req.amount, req.vat), ("261125-1", 1000, "без НДС"))
        self.assertTrue(req.offer2_text)

    def test_offer_manual_amount_and_errors(self):
        self.save()
        self.save()
        self.assertEqual(self.offer("R001", items=[]).status_code, 400)
        self.assertEqual(self.offer("R001", items=[], manual=1120, manualVat=True).status_code, 200)
        o = CommercialOffer.objects.get()
        self.assertEqual((o.net, o.vat, o.total), (1000, 120, 1120))
        self.assertEqual(self.offer("R002").status_code, 409)  # raqam band
        self.assertEqual(self.offer("R404").status_code, 404)

    # --- Excel
    def workbook(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "Запросы"
        ws.append(["№", "Дата поступления", "Краткое название", "Статус", "Сумма ТКП", "Валюта", "Папка на Диске", "Проект в финансах"])
        ws.append(["R007", "05.10.2026", "Котельная", "Выигран", "1 200,50", "USD", "papka", "P1"])
        ws.append(["R008", None, "Склад", "Непонятно", None, "сум", "https://d.example/x", "Нет такого"])
        c = wb.create_sheet("Контакты запросов")
        c.append(["Запрос №", "Имя", "Телефон"])
        c.append(["R007", "Али", 998901234567])
        t = wb.create_sheet("ТКП")
        t.append(["Запрос №", "№ ТКП", "Дата", "Версия", "Итого", "Валюта", "Кто", "Данные (не редактировать)"])
        t.append(["R007", "261005-1", "05.10.2026", 1, 1200, "USD", "Sardor", '{"items": []}'])
        lib = wb.create_sheet("Справочник ТКП")
        lib.append(["Раздел", "Группа", "Текст", "Цена без НДС, сум", "Дней", "По умолчанию", "Порядок"])
        lib.append(["Позиция", "РП", "АР", 5000000, 10, "Да", 1])
        lib.append(["Настройка", None, "Ставка НДС, %", 15, None, None, 1])
        buf = io.BytesIO()
        wb.save(buf)
        return SimpleUploadedFile("f.xlsx", buf.getvalue())

    def imp(self, f):
        self.client.force_login(self.admin)
        return self.client.post(reverse("pult:api_request_import"), {"file": f})

    def test_import_is_repeatable_and_keeps_platform_edits(self):
        self.client.force_login(self.boss)
        denied = self.client.post(reverse("pult:api_request_import"), {"file": self.workbook()})
        self.assertEqual(denied.status_code, 403)
        counts = self.imp(self.workbook()).json()["counts"]
        self.assertEqual((counts["requests"], counts["contacts"], counts["offers"], counts["library"]), (2, 1, 1, 2))
        r7, r8 = CommercialRequest.objects.get(number="R007"), CommercialRequest.objects.get(number="R008")
        self.assertEqual((r7.amount, r7.currency, r7.project, r7.received.isoformat()), (1200.5, "USD", self.project, "2026-10-05"))
        self.assertEqual((r7.folder, r8.folder, r8.status), ("", "https://d.example/x", "Новый"))
        self.assertIn("Непонятно", r8.note)
        self.assertEqual(OfferLibraryItem.objects.get(text="Ставка НДС, %").value, "15")
        r7.short = "O'zgargan"
        r7.save()
        RequestContact.objects.all().delete()
        again = self.imp(self.workbook()).json()["counts"]
        self.assertEqual((again["requests"], again["contacts"], again["offers"], again["skipped"]), (0, 0, 0, 2))
        r7.refresh_from_db()
        self.assertEqual(r7.short, "O'zgargan")
        self.assertEqual(self.save().json()["no"], "R009")

    def test_import_rejects_wrong_files(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.assertEqual(self.imp(SimpleUploadedFile("f.xlsx", b"not excel")).status_code, 400)
        self.client.force_login(self.boss)
        self.assertEqual(self.client.post(reverse("pult:api_request_import"), {}).status_code, 400)

    # --- imzo va muhr
    def upload(self, user, **files):
        self.client.force_login(user)
        return self.client.post(reverse("pult:api_seal_upload"), files)

    def test_seal_is_encrypted_audited_and_limited(self):
        self.assertEqual(self.upload(self.boss, seal=self.png(), sign=self.png()).status_code, 403)
        self.assertEqual(self.upload(self.admin, seal=self.png(fmt="JPEG")).status_code, 400)
        self.assertEqual(self.upload(self.admin, seal=self.png(), sign=self.png()).status_code, 200)
        self.assertNotIn("iVBOR", SealImage.objects.get(kind="seal").encrypted)
        url = reverse("pult:api_seal")
        out = self.post(self.admin, url, {"doc": "kp.pdf"}).json()
        self.assertTrue(out["images"]["seal"].startswith("iVBOR"))
        self.assertTrue(AuditLog.objects.filter(action="seal_used", user=self.admin, details__document="kp.pdf").exists())
        # Old signer lists must not override the administrator requirement.
        self.assertEqual(self.post(self.boss, url, {}).status_code, 403)
        PultSettings.load().signers.add(self.boss)
        self.assertEqual(self.post(self.boss, url, {}).status_code, 403)
        PultSettings.load().signers.add(self.gip)  # bo'limni ko'rmaydigan odam imzolay olmaydi
        self.assertEqual(self.post(self.gip, url, {}).status_code, 403)


class DispatcherTests(PultTestBase):
    """Telegram dispetcheri: qabul/rad, foiz tugmalari, 50% fayl, trevoga, KPI."""

    def setUp(self):
        super().setUp()
        from datetime import date
        from unittest import mock

        self.day = date(2026, 10, 28)  # chorshanba — ish kuni
        for target in ("apps.pult.services.today", "apps.pult.dispatcher.today", "apps.pult.tasks.today"):
            patcher = mock.patch(target, return_value=self.day)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.send = mock.patch("apps.telegram_bot.services.send_message").start()
        self.addCleanup(mock.patch.stopall)
        User.objects.filter(pk=self.worker.pk).update(telegram_chat_id="900")
        User.objects.filter(pk=self.other.pk).update(telegram_chat_id="901")
        self.worker.refresh_from_db()

    def cb(self, data, chat="900"):
        from .dispatcher import handle_callback
        return handle_callback(chat, data)

    def set_wf(self, **fields):
        for k, v in fields.items():
            setattr(self.wf, k, v)
        save_workflow(self.task, self.wf)

    def buttons_sent(self):
        return [data for call in self.send.call_args_list for row in (call.kwargs.get("buttons") or []) for _l, data in row]

    def request_approval(self):
        User.objects.filter(pk=self.boss.pk).update(telegram_chat_id="902")
        self.set_wf(status="В работе", flow="Проект", stage="Проектирование", section=7,
                    days=7, start_date=self.day, done=0.65, amount=215000, tz="Technical brief")
        PlanRow.objects.create(id=7, project=self.project, wbs="1.1", code="AR", name="Facade", task=self.wf.number)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.act(self.worker, "to_appr", {"what": "Check doors"})
            self.assertEqual(response.status_code, 200, response.content)
            self.send.assert_not_called()
        self.refresh()
        return self.buttons_sent()

    def test_detailed_approval_and_estimate_transition(self):
        from .plan import apply_sync
        from .services import board_column

        self.task.description = "Door specification"
        self.task.save()
        self.task.comments.create(user=self.gip, content="Comment " + "📐" * 4200 + " End")
        self.task.attachments.create(user=self.worker, file="tasks/test.pdf", filename="test.pdf", file_size=45)
        self.task.pult_reports.create(author=self.worker, date=self.day, done=.4, comment="First draft")
        yes, no = self.request_approval()
        parts = [c for c in self.send.call_args_list if c.args[0] == "902"]
        self.assertGreater(len(parts), 1)
        full = "\n".join(c.args[1] for c in parts)
        for field in ("AR drawings", "P1", "Facade", "Check doors", "Worker", "Gip", "65%",
                      "Technical brief", "215 000", "First draft", "Comment", "End", "test.pdf",
                      "Door specification", str(self.task.attachments.get().pk), str(self.task.pk)):
            self.assertIn(field, full)
        self.assertEqual(full.count("📐"), 4200)
        self.assertEqual(full.count("Check doors"), 1)
        self.assertTrue(all(len(c.args[1].encode("utf-16-le")) <= 8192 for c in parts))
        self.assertTrue(all(not c.kwargs["buttons"] for c in parts[:-1]))
        self.assertTrue(parts[-1].kwargs["buttons"])
        self.assertLessEqual(len(yes.encode()), 64)
        self.assertIn("Смета", self.cb(yes, "902").text)
        self.cb(no, "902")
        self.refresh()
        self.assertIsNone(self.wf.approval_token)
        self.assertEqual(board_column(self.wf.status, self.wf.stage), "smeta")
        self.assertTrue(AuditLog.objects.filter(user=self.boss, details__source="telegram").exists())
        counts = apply_sync(self.boss, {"project": "P1", "taskNew": [
            {"section": 7, "assignee": "Worker", "id": -1}]}, False)
        self.assertEqual(counts["taskNew"], 0)

    def test_customer_replaces_gip_buttons_and_rejects_once(self):
        from .tasks import send_approval_request
        from .services import board_column

        old, _ = self.request_approval()
        token = self.wf.approval_token.hex
        self.send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.act(self.gip, "appr_client").status_code, 200)
        yes, no = self.buttons_sent()
        self.assertNotEqual(yes, old)
        self.assertTrue(any("Check doors" in c.args[1] and "Buyurtmachida" in c.args[1]
                            for c in self.send.call_args_list if c.args[0] == "902"))
        self.assertFalse(send_approval_request(self.wf.pk, token, str(self.boss.pk)))
        self.cb(old, "902")
        self.cb(yes, "901")
        self.cb(yes, "900")
        self.refresh()
        self.assertEqual(self.wf.status, "Согласование")
        self.assertIn("В работе", self.cb(no, "902").text)
        self.refresh()
        self.assertEqual(board_column(self.wf.status, self.wf.stage), "work")
        self.assertTrue(self.task.comments.filter(user=self.boss, content__contains="Не согласовано").exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.act(self.worker, "to_appr", {"what": "Revised"}).status_code, 200)
        self.cb(yes, "902")
        self.refresh()
        self.assertEqual(self.wf.status, "Согласование")

    def test_approval_via_board_and_edit_rechecks_admin_access(self):
        from .services import board_move, edit_task

        User.objects.filter(pk=self.other.pk).update(role=User.Role.ADMIN)
        User.objects.filter(pk=self.gip.pk).update(telegram_chat_id="903")
        member = ProjectMember.objects.get(user=self.other, project=self.project)
        member.can_edit = True
        member.save()
        self.set_wf(status="В работе")
        with self.captureOnCommitCallbacks(execute=True):
            board_move(self.boss, self.task, "appr")
        yes, no = self.buttons_sent()
        self.assertTrue(any(c.args[0] == "903" and not c.kwargs.get("buttons") for c in self.send.call_args_list))
        self.cb(no, "903")
        User.objects.filter(pk=self.other.pk).update(role=User.Role.MANAGER)
        self.cb(yes, "901")
        self.refresh()
        self.assertEqual(self.wf.status, "Согласование")
        self.send.reset_mock()
        User.objects.filter(pk=self.boss.pk).update(telegram_chat_id="902")
        with self.captureOnCommitCallbacks(execute=True):
            edit_task(self.boss, self.wf.number, {"task": "Revised plan", "project": "P1", "assignee": "Worker",
                                                 "status": "Согласование", "approver": "Заказчик"})
        self.assertFalse(any(c.args[0] == "901" for c in self.send.call_args_list))
        self.assertNotIn(yes, self.buttons_sent())
        self.assertIn("Смета", self.cb(self.buttons_sent()[0], "902").text)
        self.client.force_login(self.boss)
        response = self.client.get(reverse("tasks:board"), {"kind": "other"})
        columns = {key: cards for key, _, _, cards in response.context["columns"]}
        self.assertEqual(columns["smeta"][0]["task"], self.task)

    def test_approval_respects_telegram_preference_and_rollback(self):
        from django.db import transaction
        from apps.accounts.models import NotificationPreference
        from .services import board_move

        User.objects.filter(pk=self.boss.pk).update(telegram_chat_id="902")
        self.set_wf(status="В работе")
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                board_move(self.boss, self.task, "appr")
                transaction.set_rollback(True)
        self.refresh()
        self.assertIsNone(self.wf.approval_token)
        self.assertFalse(any(c.args[0] == "902" for c in self.send.call_args_list))
        NotificationPreference.objects.update_or_create(user=self.boss, defaults={
            "channels": {"approval": {"telegram": False}}})
        with self.captureOnCommitCallbacks(execute=True):
            board_move(self.boss, self.task, "appr")
        self.assertFalse(any(c.args[0] == "902" for c in self.send.call_args_list))

    def test_new_task_offer_has_accept_and_decline_buttons(self):
        from .services import create_task
        with self.captureOnCommitCallbacks(execute=True):
            _task, wf = create_task(self.gip, {"task": "OV", "assignee": "Worker", "project": "P1", "status": "Новая", "amount": 1500000})
            self.send.assert_not_called()
        self.assertEqual(wf.status, "Новая")
        self.assertIn(f"pd:o:{wf.number}:5", self.buttons_sent())
        self.assertIn(f"pd:d:{wf.number}", self.buttons_sent())
        self.assertIn("1 500 000", self.send.call_args.args[1])

    def test_accept_with_term(self):
        self.set_wf(status="Новая", days=5)
        reply = self.cb(f"pd:a:{self.wf.number}")
        self.refresh()
        self.assertEqual((self.wf.status, self.wf.start_date), ("В работе", self.day))
        self.assertIn("В работе", reply.text)

    def test_composition_offer_and_text_answer_update_manager_board(self):
        from .dispatcher import day_answer

        PlanRow.objects.create(id=7, project=self.project, name="AR", kind="Раздел", owner="Worker")
        body = {"project": "P1", "taskNew": [{"id": 999, "assignee": "Worker", "task": "Fasad", "section": 7}],
                "sec": [[7, {"task": 999}]]}
        for _ in range(2):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.post(self.gip, reverse("pult:api_sync"), body).status_code, 200)
        wf = TaskWorkflow.objects.get(section=7)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], "900")
        for part in ("P1", "Fasad", "necha kunda"):
            self.assertIn(part, self.send.call_args.args[1])
        self.assertIn(f"pd:k:{wf.number}", self.buttons_sent())
        self.assertIsNone(day_answer("901", "3 kun"))
        self.assertIn("01.11.2026", day_answer("900", "4 kunda").text)
        self.client.force_login(self.boss)
        board = self.client.get(reverse("pult:api_data")).json()["tasks"]
        card = next(r for r in board if r["id"] == wf.number)
        self.assertEqual((card["status"], card["plan"], card["days"]), ("В работе", "2026-11-01", 4))
        self.assertIn("Отправлено", card["telegram"])
        self.assertTrue(ProgressReport.objects.filter(task=wf.task, author=self.worker, comment__contains="Telegram").exists())

    def test_fixed_deadline_is_not_replaced_by_an_answer(self):
        from .dispatcher import day_answer

        due = self.day + timedelta(days=2)
        PlanRow.objects.create(id=7, project=self.project, name="KJ", owner="Worker", calc_finish=due)
        body = {"project": "P1", "taskNew": [{"id": 1, "assignee": "Worker", "section": 7}]}
        with self.captureOnCommitCallbacks(execute=True):
            self.post(self.gip, reverse("pult:api_sync"), body)
        wf = TaskWorkflow.objects.get(section=7)
        self.assertIn("30.10.2026", self.send.call_args.args[1])
        self.assertNotIn("necha kunda", self.send.call_args.args[1])
        self.assertIn(f"pd:a:{wf.number}", self.buttons_sent())
        day_answer("900", "9 kun", wf.number)
        self.cb(f"pd:a:{wf.number}")
        wf.refresh_from_db()
        self.assertEqual((wf.status, wf.task.deadline), ("В работе", due))

    def test_reassignment_invalidates_previous_offer_and_does_not_resend_on_title_edit(self):
        from .dispatcher import deliver_assignment

        for changes in ({"assignee": "Other"}, {"task": "New title"}):
            with self.captureOnCommitCallbacks(execute=True):
                data = {"project": "P1", "taskUpd": [{"id": self.wf.number, "set": changes}]}
                self.assertEqual(self.post(self.boss, reverse("pult:api_sync"), data).status_code, 200)
        self.assertIsNone(deliver_assignment(self.wf.pk, self.worker.pk))
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], "901")
        self.cb(f"pd:o:{self.wf.number}:5")
        self.refresh()
        self.assertIsNone(self.task.deadline)

    def test_morning_delivery_retries_failure_and_skips_finished_or_disabled(self):
        from apps.accounts.models import NotificationPreference
        from .dispatcher import deliver_assignment
        from .tasks import remind_morning_tasks

        self.set_wf(status="В работе", start_date=self.day, days=3)
        self.send.return_value = False
        self.assertFalse(deliver_assignment(self.wf.pk, self.worker.pk, self.day.isoformat()))
        self.send.return_value = True
        self.assertEqual(remind_morning_tasks(), 1)
        self.assertEqual(remind_morning_tasks(), 0)
        self.assertIn("31.10.2026", self.send.call_args.args[1])
        self.assertIn(f"pd:p:{self.wf.number}:50", self.buttons_sent())
        self.refresh()
        self.set_wf(status="Принята", telegram_reminded_on=None)
        self.assertEqual(remind_morning_tasks(), 0)
        self.set_wf(status="Новая")
        NotificationPreference.objects.update_or_create(user=self.worker, defaults={
            "channels": {"task": {"telegram": False}, "deadline": {"telegram": False}}})
        self.assertEqual(remind_morning_tasks(), 0)
        self.assertIsNone(deliver_assignment(self.wf.pk, self.worker.pk))

    def test_invalid_sync_does_not_deliver_phantom_tasks(self):
        PlanRow.objects.create(id=7, project=self.project, name="AR", owner="Worker")
        body = {"project": "P1", "taskNew": [{"assignee": "Worker", "section": 7}, {"section": -1}]}
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(self.gip, reverse("pult:api_sync"), body).status_code, 400)
        self.send.assert_not_called()
        self.assertFalse(TaskWorkflow.objects.filter(section=7).exists())

    def test_first_telegram_term_sets_the_deadline_without_approval(self):
        self.set_wf(status="Новая", days=None)
        self.cb(f"pd:o:{self.wf.number}:7")
        self.refresh()
        self.assertEqual((self.wf.status, self.wf.days), ("В работе", 7))
        self.assertEqual(self.task.deadline, self.day + timedelta(days=7))
        self.cb(f"pd:o:{self.wf.number}:3")
        self.refresh()
        self.assertEqual(self.task.deadline, self.day + timedelta(days=7))

    def test_confirm_price_and_term_then_approve_and_accept(self):
        from .dispatcher import handle_text
        self.set_wf(status="Новая", days=None)
        n = self.wf.number
        User.objects.filter(pk=self.boss.pk).update(telegram_chat_id="902")
        wait = self.cb(f"pd:q:{n}").wait
        button = handle_text("900", wait, "7, 1 500 000").buttons[0][0][1]
        self.refresh()
        self.assertIsNone(self.wf.amount)
        self.cb(button)
        self.refresh()
        self.assertEqual((self.wf.status, self.wf.days, self.wf.amount), ("На согласовании", 7, 1500000))
        self.cb(f"pd:c:{n}", chat="902")
        self.cb(f"pd:s:{n}")
        self.cb(f"pd:v:{n}", chat="902")
        self.refresh()
        self.assertEqual(self.wf.status, "Принята")

    def test_decline_asks_reason_and_returns_task_to_gip(self):
        from apps.notifications.models import Notification

        from .dispatcher import handle_text
        self.set_wf(status="Новая", days=5)
        reply = self.cb(f"pd:d:{self.wf.number}")
        self.assertEqual(reply.wait, {"a": "decline", "n": self.wf.number})
        handle_text("900", reply.wait, "ТЗ без исходных данных")
        self.refresh()
        self.assertEqual(self.wf.status, "Черновик")
        self.assertTrue(Notification.objects.filter(user=self.gip, message__contains="ТЗ без исходных данных").exists())

    def test_someone_else_cannot_press_the_buttons(self):
        self.set_wf(status="Новая", days=5)
        reply = self.cb(f"pd:a:{self.wf.number}", chat="901")
        self.refresh()
        self.assertEqual(self.wf.status, "Новая")
        self.assertTrue(reply.text.startswith("⚠️"))
        self.assertEqual(self.cb(f"pd:a:{self.wf.number}", chat="12345").text.startswith("⚠️"), False)  # ulanmagan chat

    def test_percent_report_and_mid_file_at_50(self):
        from apps.documents.models import Document

        from .dispatcher import handle_file
        self.set_wf(status="В работе", start_date=self.day - timedelta(days=2), days=10)
        reply = self.cb(f"pd:p:{self.wf.number}:50")
        self.refresh()
        self.assertAlmostEqual(self.wf.done, 0.5)
        self.assertTrue(ProgressReport.objects.filter(task=self.task, status="", done=0.5).exists())
        self.assertEqual(reply.wait, {"a": "mid", "n": self.wf.number})
        handle_file("900", reply.wait, "AR isxodnik.dwg", b"dwg-bytes")
        self.refresh()
        self.assertTrue(self.wf.mid_file_ok)
        doc = Document.objects.get(project=self.project)
        self.assertEqual((doc.original_name, doc.versions.count()), ("AR isxodnik.dwg", 1))
        self.assertIsNone(self.cb(f"pd:p:{self.wf.number}:70").wait)  # fayl bor — boshqa so'ramaydi

    def test_bad_mid_file_is_refused(self):
        from .dispatcher import handle_file
        self.set_wf(status="В работе", start_date=self.day, days=10)
        reply = handle_file("900", {"a": "mid", "n": self.wf.number}, "virus.exe", b"x")
        self.refresh()
        self.assertFalse(self.wf.mid_file_ok)
        self.assertNotIn("✅", reply.text)

    def test_100_percent_offers_submit(self):
        self.set_wf(status="В работе", start_date=self.day - timedelta(days=2), days=10)
        reply = self.cb(f"pd:p:{self.wf.number}:100")
        self.assertEqual(reply.buttons[0][0][1], f"pd:s:{self.wf.number}")
        self.cb(f"pd:s:{self.wf.number}")
        self.refresh()
        self.assertEqual(self.wf.status, "На проверке")

    def test_alarm_when_half_term_passed_below_50_once_a_day(self):
        from apps.notifications.models import Notification

        from .dispatcher import alarm_level, send_alarms
        self.set_wf(status="В работе", start_date=self.day - timedelta(days=6), days=10, done=0.2)
        self.assertEqual(alarm_level(self.task, self.wf, PultSettings.load())[0], 50)
        self.assertEqual(send_alarms(), 1)
        self.assertEqual(send_alarms(), 0)
        self.assertTrue(Notification.objects.filter(user=self.worker, title=f"Пульт: тревога №{self.wf.number}").exists())
        self.assertIn(f"pd:p:{self.wf.number}:50", self.buttons_sent())

    def test_source_at_half_term_even_with_progress_and_director_escalation(self):
        from .dispatcher import send_alarms

        self.set_wf(status="В работе", start_date=self.day - timedelta(days=5), days=10, done=0.65)
        self.assertEqual(send_alarms(), 1)
        button = f"pd:f:{self.wf.number}"
        self.assertIn(button, self.buttons_sent())
        self.assertEqual(self.cb(button).wait, {"a": "mid", "n": self.wf.number})
        self.assertIsNone(self.cb(button, chat="901").wait)
        User.objects.filter(pk=self.boss.pk).update(telegram_chat_id="902")
        self.set_wf(start_date=self.day - timedelta(days=7))
        with self.settings(GASTEC_DIRECTOR_EMAIL=self.boss.email):
            self.assertEqual(send_alarms(), 1)
            self.assertEqual(send_alarms(), 0)
        self.assertEqual(self.send.call_args.args[0], "902")
        self.assertIn("70%", self.send.call_args.args[1])

    def test_alarm_levels(self):
        from .dispatcher import alarm_level
        s = PultSettings.load()
        self.set_wf(status="В работе", start_date=self.day - timedelta(days=8), days=10, done=0.6)
        self.assertEqual(alarm_level(self.task, self.wf, s)[0], 70)
        self.set_wf(done=0.75)
        self.assertIsNone(alarm_level(self.task, self.wf, s)[0])
        self.set_wf(start_date=self.day - timedelta(days=3), done=0.1)
        self.assertIsNone(alarm_level(self.task, self.wf, s)[0])  # muddatning 30% — hali erta

    def test_daily_reminder_sends_percent_buttons_instead_of_plain_text(self):
        from .tasks import remind_daily_reports
        self.set_wf(status="В работе", start_date=self.day - timedelta(days=2), days=10)
        self.assertEqual(remind_daily_reports(), 1)
        self.assertEqual(self.send.call_count, 1)
        self.assertIn(f"pd:p:{self.wf.number}:10", self.buttons_sent())

    def test_kpi_summary_and_rank(self):
        from .dispatcher import kpi_summary, kpi_table
        self.set_wf(status="Принята", start_date=self.day - timedelta(days=5), days=10, finished_at=self.day - timedelta(days=1), done=1)
        other_task = Task.objects.create(title="KJ", project=self.project, assignee=self.other, creator=self.gip)
        owf = other_task.workflow
        owf.status, owf.start_date, owf.days, owf.finished_at, owf.reworks = "Принята", self.day - timedelta(days=9), 5, self.day, 1
        save_workflow(other_task, owf)
        table = kpi_table(self.day)
        self.assertEqual([row[0] for row in table], [self.worker.pk, self.other.pk])
        self.assertEqual(table[0][1], 5)  # muddatdan oldin +3, qayta ishlashsiz +2
        text = kpi_summary(self.worker, "ru", self.day)
        self.assertIn("— / —", text)
        settings = PultSettings.load()
        settings.min_tasks = 1
        settings.save()
        text = kpi_summary(self.worker, "ru", self.day)
        self.assertIn("1 / 2", text)
        self.assertIn("Правила KPI", text)
