from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Discipline
from apps.documents.models import Document
from apps.pult.models import CommercialRequest, PlanRow, WorkflowStatus
from apps.pult.tests import PultTestBase
from apps.tasks.models import Task

from . import reviews, services, supply
from .models import SupplyRequest


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AgentWorkflowTests(PultTestBase):
    def setUp(self):
        super().setUp()
        self.req = CommercialRequest.objects.create(
            number="R987", short="Office", project=self.project, status=CommercialRequest.Status.WON)
        self.req.offers.create(number="123", net=1000, total=1000, data={"items": [
            {"on": True, "text": "AR", "days": 2, "price": 1000}, {"on": False, "text": "Skip"}], "pay": "100%"})
        discipline, _ = Discipline.objects.get_or_create(code="AR", defaults={"name": "Architecture"})
        self.other.disciplines.add(discipline)
        self.worker.disciplines.add(discipline)
        self.url = reverse("pult:api_composition", args=[self.req.number])

    def test_preview_and_approval(self):
        self.assertEqual(self.post(self.gip, self.url, {}).status_code, 403)
        result = self.post(self.boss, self.url, {})
        self.assertEqual(result.status_code, 200, result.content)
        draft = result.json()
        self.assertFalse(PlanRow.objects.exists())
        row, = draft["rows"]
        self.assertEqual(row["owner"], self.other.full_name)
        choices = [{k: row[k] for k in ("code", "days", "owner")}]
        data = dict(draft, choices=choices, approve=True)
        self.assertEqual(self.post(self.boss, self.url, dict(data, version=0)).status_code, 409)
        response = self.post(self.boss, self.url, data)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["taskNew"], 1)
        section = PlanRow.objects.get(kind="Раздел")
        task = Task.objects.get(assignee=self.other)
        self.assertEqual(task.deadline, section.base_finish)
        self.assertEqual(section.task, task.workflow.number)
        self.assertEqual(self.post(self.boss, self.url, data).status_code, 409)
        self.assertEqual(PlanRow.objects.count(), 2)

    @patch("apps.ai_agents.supervision.notify_user")
    def test_reviews(self, notify):
        day = timezone.localdate()
        self.wf.status = WorkflowStatus.ACCEPTED
        self.wf.start_date = day - timedelta(days=8)
        self.wf.finished_at = day - timedelta(days=1)
        self.wf.days = 2
        self.wf.reworks = 2
        self.wf.save()
        PlanRow.objects.create(pk=1, project=self.project, name="AR", base_finish=day - timedelta(days=2))
        Document.objects.create(project=self.project, uploaded_by=self.boss, name="AR")
        SupplyRequest.objects.create(number=1, requested_by=self.worker, text="paper")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertGreater(reviews.kpi_review(), 0)
            self.assertGreater(reviews.plan_review(), 0)
            self.assertGreater(reviews.archive_review(), 0)
            self.assertGreater(supply.daily_digest(), 0)
            self.assertEqual(supply.daily_digest(), 0)
        self.assertTrue(any(c.args[0] == self.worker and "KPI" in c.args[2] for c in notify.call_args_list))

    def test_deadline_fallback(self):
        self.task.title = "Test task"
        self.task.deadline = timezone.localdate() + timedelta(days=60)
        self.task.save()
        with patch.object(services, "is_configured", return_value=False):
            self.assertIn("Test task", services.run_deadline_agent())

    @override_settings(GASTEC_ACCOUNTANT_EMAIL="finance@example.com")
    @patch("apps.telegram_bot.services.send_message", return_value=True)
    def test_payment_requires_two_distinct_active_admins_when_configured(self, send):
        from apps.accounts.models import User
        from apps.finance.models import AdministrativeExpense
        from . import orchestrator

        reviewer = User.objects.create_user(email="finance@example.com", role=User.Role.FINANCE,
                                            full_name="Anna", telegram_chat_id="710")
        SupplyRequest.objects.create(number=1, requested_by=self.worker, text="Paper", amount=1000)
        supply.decide(self.boss, "zr:ok:1")
        send.assert_not_called()
        self.assertFalse(AdministrativeExpense.objects.exists())
        reviewer.role = User.Role.ADMIN
        reviewer.save(update_fields=["role"])
        supply.decide(reviewer, "zr:ok:1")
        send.assert_not_called()
        self.assertFalse(AdministrativeExpense.objects.exists())
        supply.decide(self.boss, "zr:ok:1")
        self.assertFalse(AdministrativeExpense.objects.exists())
        button = send.call_args.kwargs["buttons"][0][0][1]
        orchestrator.confirm(self.worker, button)
        orchestrator.confirm(self.boss, button)
        reviewer.role = User.Role.FINANCE
        reviewer.save(update_fields=["role"])
        orchestrator.confirm(reviewer, button)
        self.assertFalse(AdministrativeExpense.objects.exists())
        reviewer.role = User.Role.ADMIN
        reviewer.save(update_fields=["role"])
        orchestrator.confirm(reviewer, button)
        orchestrator.confirm(reviewer, button)
        self.assertEqual(AdministrativeExpense.objects.count(), 1)
        self.assertEqual(SupplyRequest.objects.get().status, SupplyRequest.Status.APPROVED)

    def test_repeated_and_excess_payments_rejected(self):
        from apps.ai_agents import orchestrator
        from apps.ai_agents.tests_control import op
        from apps.finance.models import FinancialRecord
        from apps.pult.models import Contract
        from .models import PendingAction

        contract = Contract.objects.create(code="D-22", amount=9000000, currency="UZS",
                                           project=self.project, name="Person")

        def submit(amount):
            payload = op(project=self.project.name, counterparty="Person", amount=amount, contract=contract.code,
                         _offset=amount)
            pending = PendingAction.objects.create(user=self.boss, kind="project_operation", payload=payload)
            return orchestrator.confirm(self.boss, f"ag:ok:{pending.pk}")

        submit(3000000)
        submit(3000000)
        submit(7000000)
        self.assertEqual(FinancialRecord.objects.count(), 1)

    def test_won_offer_transfers_project_and_prevents_cross_project_drafts(self):
        from apps.projects.models import Project
        from . import coordinator, tkp
        from .models import AgentAssignment

        tkp.handoff(self.boss, self.req)
        cards = AgentAssignment.objects.filter(owner=self.boss)
        self.assertEqual(cards.filter(project=self.project).count(), 2)
        unrelated = Project.objects.create(name="Other", created_by=self.boss)
        for card in cards:
            card.project = unrelated
            with self.assertRaises(ValueError):
                coordinator.report(card, "")

    def test_contract_from_approved_offer(self):
        from .secretary import contract_preview
        result = contract_preview(self.boss, self.req.number)
        self.assertIn("100%", result)
        self.assertIn("1,000.00", result)
        self.assertNotIn("Skip", result)
        self.req.offers.update(total=800)
        with self.assertRaises(ValueError):
            contract_preview(self.boss, self.req.number)

    def test_scheduled_and_urgent_purchases(self):
        data = {"items": "Paper", "currency": "UZS", "amount": 1000}
        self.boss.telegram_chat_id = "771"
        self.boss.save()
        with patch.object(supply, "ask_json", return_value=data), patch("apps.telegram_bot.services.send_message") as send:
            supply.request_from_text(self.worker, "Paper")
            send.assert_not_called()
            supply.request_from_text(self.worker, "Urgent paper")
            self.assertEqual(send.call_count, 1)

    def test_drawing_review_and_print_ticket(self):
        from worker.handlers.normcontrol import check_references
        from .coordinator import print_settings
        sheets = [{"sheet": str(i), "facts": []} for i in range(1, 4)]
        check_references(sheets, ["Лист 1\nсм. лист 3", "Лист 2\nсм. лист 1", "Лист 2"])
        self.assertIn("sheet 3", sheets[0]["facts"][0])
        self.assertEqual(sheets[1]["facts"], [])
        self.assertIn("duplicate", sheets[2]["facts"][0])
        params = print_settings("A1, 3 nusxa, buklash: A4, muqova: spiral")
        self.assertEqual(params, {"copies": 3, "folding": "A4", "binding": "spiral"})
