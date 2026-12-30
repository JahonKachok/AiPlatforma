import uuid
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.documents.models import Document, DocumentVersion
from apps.projects.models import Project
from apps.worker.models import JobKind, WorkerJob

from . import coordinator
from .models import AgentAssignment
from .monitoring import AGENT_NAMES


class CoordinatorTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="boss@example.org", full_name="Boss", role="admin")
        self.client.force_login(self.user)
        self.url = reverse("ai_agents:coordinator")

    def test_roles_and_ambiguous_input(self):
        lines = ["Xodimlar yuklamasini ko‘rsat", "KPI reytingi", "Финансовый баланс",
                 "Ofis xarajatlari", "Tarjima qil", "DWG ni PDF ga chiqar", "GOST bo‘yicha rasmiylashtir",
                 "Normokontrol", "Hujjatni top", "Shartnoma tayyorla", "ТКП R001", "Loyiha tarkibi R001"]
        self.assertEqual({key for _, key in coordinator.plan("\n".join(lines))}, set(AGENT_NAMES))
        self.assertEqual(coordinator.classify("Buni tayyorla"), "")
        self.assertEqual(coordinator.classify("KPI moliya"), "")
        self.assertEqual(len(coordinator.plan("KPI va ofis xarajatlari")), 2)
        with self.assertRaises(ValueError):
            coordinator.plan("KPI\n" * 21)

    def test_project_and_deadline_web_and_telegram(self):
        from .telegram_coordinator import handle

        self.user.telegram_chat_id = "450"
        self.user.save()
        first = Project.objects.create(name="Zavod", created_by=self.user)
        other = Project.objects.create(name="Ofis", created_by=self.user)
        text = "Проект: Zavod\nСрок: 31.12.2099 17:30\nWord faylini PDFga o‘tkaz"
        replies = handle(self.user, "/coordinator " + text, 450, 19)
        self.assertIn("Zavod", replies[0].text)
        self.assertIn("31.12.2099 17:30", replies[0].text)
        card = AgentAssignment.objects.get()
        self.assertEqual(card.project, first)
        self.assertEqual(card.agent, "printer")
        self.assertEqual(timezone.localtime(card.due_at).hour, 17)
        for project in (first, other):
            self.client.post(self.url, {"mode": "assign", "batch": uuid.uuid4(),
                                        "brief": text.replace("Zavod", project.name)})
        self.assertEqual(AgentAssignment.objects.count(), 2)
        question = handle(self.user, "/coordinator Word faylini PDFga o‘tkaz", 450, 20)
        self.assertIn("Loyiha:", question[0].text)
        self.assertEqual(AgentAssignment.objects.count(), 2)
        for project in (first, other):
            doc = Document.objects.create(project=project, uploaded_by=self.user, name=project.name, file="plan.docx")
            DocumentVersion.objects.create(document=doc, file="plan.docx", uploaded_by=self.user, version_number="1")
        page = self.client.get(self.url, {"card": card.pk})
        self.assertContains(page, "Zavod · Zavod")
        self.assertNotContains(page, "Ofis · Ofis")
        with self.assertRaises(ValueError):
            coordinator.execute(card, {"document": doc.pk})
        self.assertFalse(WorkerJob.objects.exists())
        self.assertEqual(coordinator.report(AgentAssignment(owner=self.user, agent="archivist", project=first),
                                            "Ofis"), "Hujjat topilmadi.")

    def test_clarification_before_any_assignment(self):
        Project.objects.create(name="Demo", created_by=self.user)
        Project.objects.create(name="Demo", created_by=self.user)
        for field in ("Loyiha: Demo", "Проект: xxx", "Muddat: 31.02.2099", "Срок: 01.01.2001",
                      "Muddat: 2099-12-31\nСрок: 31.12.2099"):
            with self.subTest(field=field):
                response = self.client.post(self.url, {"mode": "assign", "batch": uuid.uuid4(),
                                                       "brief": "KPI\n" + field})
                self.assertIn("brief", response.context["form"].errors)
                self.assertFalse(AgentAssignment.objects.exists())

    @patch("apps.ai_agents.services.is_configured", return_value=True)
    @patch("apps.ai_agents.services.ask_json", return_value={"agents": ["other"]})
    def test_model_cannot_invent_an_agent(self, ask, configured):
        self.assertEqual(coordinator.plan("???", True), [("???", "")])
        ask.assert_called_once()

    def test_batch_replay_and_reports(self):
        data = {"batch": uuid.uuid4(), "brief": "KPI\nXodimlar yuklamasi\nOfis xarajatlari\nMoliya balansi"}
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertEqual(AgentAssignment.objects.count(), 4)
        for item in AgentAssignment.objects.all():
            url = reverse("ai_agents:assignment", args=[item.pk])
            self.client.post(url, {"action": "run", "agent": item.agent})
            item.refresh_from_db()
            self.assertTrue(item.result, item.agent)
        self.assertContains(self.client.get(self.url), "Tayyor", count=4)

    def test_permissions_and_manual_assignment(self):
        item = AgentAssignment.objects.create(owner=self.user, brief="Aniqlash")
        url = reverse("ai_agents:assignment", args=[item.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url, {"action": "assign", "agent": "kpi"})
        item.refresh_from_db()
        self.assertEqual(item.agent, "kpi")
        self.client.force_login(User.objects.create_user(email="other@example.org", role="manager"))
        self.assertEqual(self.client.post(url, {"action": "run", "agent": "kpi"}).status_code, 404)
        self.client.force_login(User.objects.create_user(email="employee@example.org", role="designer"))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_manager_can_view_own_history_but_cannot_assign_run_or_use_old_buttons(self):
        from django.core.exceptions import PermissionDenied
        from . import telegram_coordinator

        viewer = User.objects.create_user(email="readonly@test.org", role="manager", telegram_chat_id="654")
        card = AgentAssignment.objects.create(owner=viewer, agent="kpi", brief="Old card")
        unknown = AgentAssignment.objects.create(owner=viewer, brief="Unknown agent")
        self.client.force_login(viewer)
        page = self.client.get(self.url)
        self.assertContains(page, card.brief)
        self.assertNotContains(page, 'name="action"')
        self.assertNotContains(page, 'name="mode"')
        for mode in ("run", "assign"):
            result = self.client.post(self.url, {"batch": uuid.uuid4(), "brief": "KPI", "mode": mode})
            self.assertEqual(result.status_code, 403)
        for action in ("assign", "run", "deadline"):
            url = reverse("ai_agents:assignment", args=[card.pk])
            self.assertEqual(self.client.post(url, {"action": action, "agent": "kpi"}).status_code, 403)
        replies = telegram_coordinator.handle(viewer, "/coordinator", 654, 1)
        self.assertFalse(any(r.buttons for r in replies))
        telegram_coordinator.handle(viewer, "/coordinator KPI", 654, 2)
        telegram_coordinator.callback(viewer, f"co:run:{card.pk}:kpi", 654)
        telegram_coordinator.callback(viewer, f"co:set:{unknown.pk}:dispatcher", 654)
        with self.assertRaises(PermissionDenied):
            coordinator.assign(viewer, uuid.uuid4(), [("KPI", "kpi")])
        with self.assertRaises(PermissionDenied):
            coordinator.execute(card, {})
        card.refresh_from_db()
        unknown.refresh_from_db()
        self.assertEqual(AgentAssignment.objects.count(), 2)
        self.assertFalse(unknown.agent)
        self.assertIsNone(card.started_at)
        self.assertIsNone(card.finished_at)

    def test_worker_receives_only_one_valid_job(self):
        project = Project.objects.create(name="Demo", created_by=self.user)
        doc = Document.objects.create(project=project, uploaded_by=self.user, name="Plan", file="plan.xlsx")
        DocumentVersion.objects.create(document=doc, file="plan.xlsx", uploaded_by=self.user, version_number="1")
        item = AgentAssignment.objects.create(owner=self.user, agent="translator", brief="Tarjima")
        self.assertContains(self.client.get(self.url), "Demo · Plan")
        url = reverse("ai_agents:assignment", args=[item.pk])
        data = {"action": "run", "agent": item.agent, "document": doc.pk}
        self.client.post(url, data)
        self.assertFalse(WorkerJob.objects.exists())
        for _ in range(2):
            self.client.post(url, {**data, "language": "ru"})
        job = WorkerJob.objects.get()
        self.assertEqual(job.kind, JobKind.XLSX_TRANSLATE)
        self.assertEqual(job.params, {"target_lang": "ru"})
        self.assertContains(self.client.get(self.url), "Navbatda")

    def test_mixed_preview_and_invalid_drawing_are_independent(self):
        from pathlib import Path

        sample = Path(__file__).with_name("example_uz.txt").read_text(encoding="utf-8")
        data = {"mode": "assign", "batch": uuid.uuid4(), "brief": sample}
        response = self.client.post(self.url, data)
        self.assertTrue(response.context["preview"])
        self.assertEqual(len(response.context["results"]), 11)
        self.assertNotContains(response, "7 300 000")
        response = self.client.post(self.url, {**data, "mode": "run", "drawing": "missing"})
        self.assertIn("drawing", response.context["form"].errors)
        self.assertContains(response, "7 300 000")
        self.assertContains(response, "Fayl kerak", count=3)
        self.assertFalse(AgentAssignment.objects.exists())
        self.assertFalse(WorkerJob.objects.exists())

    def test_mixed_request_is_executed_without_database_writes(self):
        from pathlib import Path
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        sample = Path(__file__).with_name("example_uz.txt").read_text(encoding="utf-8")
        brief = '"' + "\\\n".join(sample.splitlines()) + '"'
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(self.url, {"mode": "run", "batch": uuid.uuid4(), "brief": brief})
        writes = [q["sql"] for q in queries if q["sql"].startswith(("INSERT", "DELETE", "UPDATE"))]
        self.assertEqual(writes, [])
        results = response.context["results"]
        self.assertEqual([r["key"] for r in results], [
            "dispatcher", "kpi", "treasurer", "quartermaster", "translator", "printer",
            "gost", "norm_control", "archivist", "secretary", "overview"])
        self.assertIn("Tasdiq", results[0]["state"])
        self.assertIn("PDF tayyorlash", results[0]["body"])
        self.assertIn("7 300 000", results[2]["body"])
        self.assertIn("1 340 000", results[3]["body"])
        self.assertIn("Gas metering unit", results[4]["body"])
        self.assertIn("TEST-01", results[9]["body"])
        self.assertIn("Rahbar hisoboti", results[10]["body"])
        self.assertEqual(sum("Chizmani tanlang" in r["body"] for r in results), 3)
        self.assertContains(response, 'class="batch-result"', count=11)

    def test_word_to_pdf_batch_and_manual_assignment(self):
        project = Project.objects.create(name="Sinov", created_by=self.user)
        docs = []
        for name in ("letter.docx", "old.DOC", "drawing.dwg"):
            doc = Document.objects.create(project=project, uploaded_by=self.user, name=name, file=name)
            DocumentVersion.objects.create(document=doc, file=name, uploaded_by=self.user, version_number="1")
            docs.append(doc)
        page = self.client.get(self.url + "?word=1")
        self.assertContains(page, "letter.docx")
        self.assertContains(page, "old.DOC")
        self.assertNotContains(page, "drawing.dwg")
        data = {"mode": "run", "batch": uuid.uuid4(), "brief": page.context["form"].initial["brief"]}
        self.assertContains(self.client.post(self.url, {**data, "drawing": docs[2].pk}), "Fayl kerak")
        self.assertFalse(WorkerJob.objects.exists())
        for _ in range(2):
            self.client.post(self.url, {**data, "drawing": docs[0].pk})
        self.assertEqual(WorkerJob.objects.get().kind, JobKind.DOCX_TO_PDF)
        self.assertEqual(AgentAssignment.objects.get().agent, "printer")
        item = AgentAssignment.objects.create(owner=self.user, agent="printer", brief="old.DOC в PDF")
        url = reverse("ai_agents:assignment", args=[item.pk])
        self.client.post(url, {"action": "run", "agent": "printer", "document": docs[1].pk})
        self.assertEqual(WorkerJob.objects.filter(kind=JobKind.DOCX_TO_PDF, then="",
                                                  params__separate_output=True).count(), 2)

    def test_open_bot_card_is_reused_for_web_file_run(self):
        from .telegram_coordinator import handle

        self.user.telegram_chat_id = "450"
        self.user.save()
        handle(self.user, "/coordinator Word faylini PDFga o‘tkaz", 450, 77)
        card = AgentAssignment.objects.get()
        project = Project.objects.create(name="Demo", created_by=self.user)
        doc = Document.objects.create(project=project, uploaded_by=self.user, name="Plan", file="plan.docx")
        DocumentVersion.objects.create(document=doc, file="plan.docx", uploaded_by=self.user, version_number="1")
        for _ in range(2):
            self.client.post(self.url, {"mode": "run", "batch": uuid.uuid4(), "brief": "Word faylini PDFga o'tkaz.",
                                        "drawing": doc.pk})
        self.assertEqual(AgentAssignment.objects.get().pk, card.pk)
        self.assertEqual(WorkerJob.objects.get().agentassignment.pk, card.pk)

    def test_worker_batch_replay(self):
        from pathlib import Path

        project = Project.objects.create(name="Test", created_by=self.user)
        doc = Document.objects.create(project=project, uploaded_by=self.user, name="Layout", file="drawing.dwg")
        DocumentVersion.objects.create(document=doc, file="drawing.dwg", uploaded_by=self.user, version_number="1")
        data = {"mode": "run", "batch": uuid.uuid4(), "drawing": doc.pk,
                "brief": Path(__file__).with_name("example_uz.txt").read_text(encoding="utf-8")}
        for _ in range(2):
            self.assertContains(self.client.post(self.url, data), "Natijalar")
        self.assertEqual(AgentAssignment.objects.count(), 3)
        self.assertEqual(WorkerJob.objects.count(), 3)
        self.assertEqual(set(WorkerJob.objects.filter(params__separate_output=True).values_list("kind", flat=True)),
                         {JobKind.DWG_PRINT, JobKind.GOST_FORMAT, JobKind.NORM_CONTROL})

    def test_math_uses_input_and_invalid_item_does_not_block_other_work(self):
        from .briefs import estimate

        self.assertIn("42 000", estimate("Ofis uchun 2 dona qalam 21 000 so'mdan"))
        items = coordinator.plan("5 mln so'm budjet qoldiq\\3 mln so'm budjetdan 500 ming so'm sarflandi")
        rows = coordinator.run_batch(self.user, uuid.uuid4(), items)
        self.assertEqual(rows[0]["state"], "Aniqlashtirish kerak")
        self.assertIn("2 500 000", rows[1]["body"])

    def test_weekly_metrics_and_recent_archive(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.tasks.models import Task
        from . import briefs

        p = Project.objects.create(name="Demo", created_by=self.user)
        today = timezone.localdate()
        for i in range(7):
            doc = Document.objects.create(name=f"Газопровод {i}", project=p, uploaded_by=self.user)
            Document.objects.filter(pk=doc.pk).update(updated_at=timezone.now()-timedelta(days=7-i))
        docs = briefs.search_archive(self.user, "Arxivdan gaz ta’minoti bilan bog‘liq oxirgi 5 ta hujjatni top")
        self.assertEqual([d["name"] for d in docs], [f"Газопровод {i}" for i in range(6, 1, -1)])
        t = Task.objects.create(project=p, assignee=self.user, creator=self.user, title="Finished",
                                status=Task.Status.COMPLETED, deadline=today-timedelta(days=3))
        t.workflow.finished_at = today-timedelta(days=1)
        t.workflow.save()
        Task.objects.create(project=p, creator=self.user, assignee=self.user,
                            title="Late", deadline=today-timedelta(days=1))
        text = briefs.performance(self.user, today, 7)
        self.assertIn("50%", text)
        self.assertIn("Kechiktirilgan (2)", text)
        self.assertIn("Bajarilgan (1)", text)
        self.assertIn("Tugallanmagan (1)", text)
        other = Project.objects.create(name="Other", created_by=self.user)
        Task.objects.create(project=other, creator=self.user, assignee=self.user, title="Outside",
                            deadline=today-timedelta(days=2))
        scoped = briefs.overview(self.user, today, project=p)
        self.assertIn("Late", scoped)
        self.assertNotIn("Outside", scoped)
        self.assertEqual(briefs.search_archive(self.user, "Arxivdan gaz ta’minoti bilan bog‘liq", project=other), [])
