from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_celery_beat.models import PeriodicTask

from apps.accounts.models import User
from apps.documents.models import Document, DocumentVersion
from apps.projects.models import Project
from apps.worker.models import JobStatus
from apps.worker.services import claim

from . import coordinator, supervision
from .models import AgentAction, AgentAssignment, PendingAction, SupplyRequest
from .tasks import check_agent_acceptance, coordinator_digest


@override_settings(GASTEC_DIRECTOR_EMAIL="director@example.org")
class SupervisionTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_user(email="director@example.org", role="admin", full_name="Director")
        self.owner = User.objects.create_user(email="admin@example.org", role="admin", full_name="Admin")
        self.now = timezone.now()
        self.url = reverse("ai_agents:coordinator")
        self.client.force_login(self.owner)
        patcher = patch("apps.ai_agents.supervision.notify_user")
        self.notify = patcher.start()
        self.addCleanup(patcher.stop)

    def card(self, **fields):
        data = dict(owner=self.owner, agent="kpi", brief="Private details",
                    assigned_at=self.now - timedelta(minutes=15))
        return AgentAssignment.objects.create(**{**data, **fields})

    def check(self):
        with self.captureOnCommitCallbacks(execute=True):
            return check_agent_acceptance()

    def test_boundary_replay_and_privacy(self):
        item = self.card()
        self.card(assigned_at=self.now - timedelta(minutes=14, seconds=59))
        self.card(agent="")
        self.card(finished_at=self.now)
        self.card(started_at=self.now)
        with patch("django.utils.timezone.now", return_value=self.now):
            self.assertEqual(self.check(), 1)
            self.assertEqual(self.check(), 0)
            page = self.client.get(self.url, {"state": "late"})
            self.assertEqual(list(page.context["page"]), [item])
        self.assertContains(page, "Qabul kechikdi")
        self.assertEqual(self.notify.call_count, 2)
        owner, director = self.notify.call_args_list
        self.assertEqual(owner.args[0], self.owner)
        self.assertIn(f"card={item.pk}", owner.kwargs["link"])
        self.assertEqual(director.args[0], self.boss)
        self.assertNotIn(item.brief, director.args[3])
        self.assertEqual(AgentAction.objects.filter(action="acceptance_late").count(), 1)
        self.client.force_login(self.boss)
        self.assertNotContains(self.client.get(owner.kwargs["link"]), item.brief)

    def test_owner_is_director_and_reassignment(self):
        item = self.card(owner=self.boss)
        self.assertEqual(self.check(), 1)
        self.notify.assert_called_once()
        self.client.force_login(self.boss)
        url = reverse("ai_agents:assignment", args=[item.pk])
        self.client.post(url, {"action": "assign", "agent": item.agent})
        item.refresh_from_db()
        self.assertIsNotNone(item.reminded_at)
        self.client.post(url, {"action": "assign", "agent": "dispatcher"})
        item.refresh_from_db()
        self.assertIsNone(item.reminded_at)
        self.assertGreaterEqual(item.assigned_at, self.now)
        self.assertEqual(self.check(), 0)
        coordinator.execute(item, {})
        self.assertEqual(supervision.tracked(AgentAssignment.objects.all(), self.now).get().state, "done")

    def file_card(self):
        project = Project.objects.create(name="Project", created_by=self.owner)
        doc = Document.objects.create(project=project, uploaded_by=self.owner, name="Plan", file="plan.dwg")
        DocumentVersion.objects.create(document=doc, file="plan.dwg", uploaded_by=self.owner, version_number="1")
        item = self.card(agent="printer", brief="DWG ni PDF ga chiqar")
        coordinator.execute(item, {"document": doc.pk})
        item.refresh_from_db()
        return item

    def test_file_waits_for_first_worker_claim_and_retry_does_not_reopen_timer(self):
        item = self.file_card()
        self.assertEqual(self.check(), 0)
        self.assertEqual(item.assigned_at, item.job.created_at)
        AgentAssignment.objects.filter(pk=item.pk).update(assigned_at=self.now-timedelta(minutes=16))
        self.assertEqual(self.check(), 1)
        self.assertContains(self.client.get(self.url, {"state": "late"}), "hali faylni olmadi")
        job = claim("workstation")
        self.assertEqual(job.pk, item.job.pk)
        self.assertEqual(self.client.get(self.url, {"state": "running"}).context["page"].paginator.count, 1)
        job.status = JobStatus.QUEUED
        job.save()
        self.assertEqual(supervision.tracked(AgentAssignment.objects.all(), self.now).get().state, "running")

    def test_deadline_is_independent_of_acceptance_and_worker_handoff(self):
        item = self.file_card()
        item.due_at = self.now - timedelta(minutes=2)
        item.save(update_fields=["due_at"])
        self.card(due_at=item.due_at, finished_at=self.now)
        self.card(due_at=self.now + timedelta(days=1))
        self.card()
        job = claim("workstation")
        page = self.client.get(self.url, {"state": "overdue"})
        self.assertEqual(list(page.context["page"]), [item])
        self.assertEqual(page.context["page"][0].state, "running")
        with self.captureOnCommitCallbacks(execute=True):
            coordinator_digest()
        summary = self.notify.call_args.args[3]
        self.assertIn(f"Bajarish muddati o‘tdi — 1 · #{item.pk}", summary)
        self.assertNotIn(item.brief, summary)
        job.status = JobStatus.DONE
        job.save()
        self.assertEqual(self.client.get(self.url, {"state": "overdue"}).context["overdue_count"], 0)

    def test_manager_email_does_not_grant_escalations_or_digest(self):
        self.boss.role = User.Role.MANAGER
        self.boss.save(update_fields=["role"])
        self.assertEqual(list(supervision.report_recipients()), [self.owner])
        self.card(owner=self.boss)
        self.assertEqual(self.check(), 1)
        self.notify.assert_called_once()
        self.assertEqual(self.notify.call_args.args[0], self.owner)
        self.notify.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            coordinator_digest()
        self.notify.assert_called_once()
        self.assertEqual(self.notify.call_args.args[0], self.owner)

    def test_deadline_confirmation_owner_and_closed_card(self):
        item = self.card()
        url = reverse("ai_agents:assignment", args=[item.pk])
        payload = {"action": "deadline", "deadline": "2099-01-01T14:30"}
        self.client.force_login(self.boss)
        self.assertEqual(self.client.post(url, payload).status_code, 404)
        manager = User.objects.create_user(email="deadline-viewer@example.org", role="manager")
        other = self.card(owner=manager)
        self.client.force_login(manager)
        self.assertEqual(self.client.post(reverse("ai_agents:assignment", args=[other.pk]), payload).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(url, payload)
        item.refresh_from_db()
        self.assertEqual(timezone.localtime(item.due_at).hour, 14)
        self.assertEqual(item.assigned_at, self.now - timedelta(minutes=15))
        self.assertContains(self.client.get(self.url), "2099-01-01T14:30")
        AgentAssignment.objects.filter(pk=item.pk).update(finished_at=self.now)
        self.client.post(url, {**payload, "deadline": "2099-02-01T13:00"})
        item.refresh_from_db()
        self.assertEqual(timezone.localtime(item.due_at).month, 1)
        self.assertEqual(AgentAction.objects.filter(action="deadline").count(), 1)

    def test_daily_snapshot_once_includes_job_state_and_only_today_completions(self):
        self.file_card()
        self.card(finished_at=self.now)
        self.card(finished_at=self.now-timedelta(days=1))
        self.card(agent="")
        self.card()
        PendingAction.objects.create(user=self.boss, kind="task_create")
        PendingAction.objects.create(user=self.owner, kind="task_create")
        PendingAction.objects.create(user=self.boss, kind="office_expense", done_at=self.now)
        expired = PendingAction.objects.create(user=self.boss, kind="project_operation")
        PendingAction.objects.filter(pk=expired.pk).update(created_at=self.now-timedelta(days=2))
        SupplyRequest.objects.create(requested_by=self.owner, text="Private details", number=1)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(coordinator_digest(), "reported")
            self.assertEqual(coordinator_digest(), "skipped: already reported")
        self.notify.assert_called_once()
        self.assertEqual(self.notify.call_args.args[0], self.boss)
        summary = self.notify.call_args.args[3]
        for line in ("Ochiq — 3", "Bugun yakunlangan — 1", "Agent kerak — 1", "Qabul kechikdi — 1",
                     "Qabul kutilmoqda — 1"):
            self.assertIn(line, summary)
        self.assertNotIn("Private details", summary)
        self.assertIn("vazifalar 1, moliya 0, xaridlar 1", summary)

    @override_settings(GASTEC_DIRECTOR_EMAIL="")
    def test_admin_receives_digest_when_director_unset(self):
        self.boss.is_active = False
        self.boss.save(update_fields=["is_active"])
        self.card()
        self.assertEqual(self.check(), 1)
        self.notify.assert_called_once()
        self.assertEqual(self.notify.call_args.args[0], self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(coordinator_digest(), "reported")
        self.assertEqual(self.notify.call_args.args[0], self.owner)
        self.assertIn("Vazifalar · ochiq", self.notify.call_args.args[3])

    def test_coordinator_only_schedule_and_board(self):
        self.assertContains(self.client.get(self.url), "Jadval o‘chirilgan yoki sozlanmagan")
        call_command("setup_pult_periodic_tasks", coordinator_only=True, verbosity=0)
        self.assertFalse(PeriodicTask.objects.filter(name="pult_daily_report_reminder").exists())
        page = self.client.get(self.url)
        self.assertContains(page, "Kunlik hisobot · 17:30")
        self.assertContains(page, "birinchi ishga tushirish kutilmoqda")
        PeriodicTask.objects.filter(name="coordinator_acceptance").update(last_run_at=self.now-timedelta(minutes=5))
        self.assertContains(self.client.get(self.url), "rejalashtiruvchini tekshiring")

    def test_board_distinguishes_dispatch_from_success_and_reports_failure(self):
        from .models import CoordinatorRun

        call_command("setup_pult_periodic_tasks", coordinator_only=True, verbosity=0)
        job = PeriodicTask.objects.get(name="coordinator_acceptance")
        job.last_run_at = self.now
        job.save()
        page = self.client.get(self.url)
        self.assertContains(page, "bajarilishini tekshiring")
        self.assertEqual(self.check(), 0)
        page = self.client.get(self.url)
        self.assertContains(page, "bajarildi")
        self.assertNotContains(page, "bajarilishini tekshiring")
        before = CoordinatorRun.objects.get(name=job.name).finished_at
        with patch.object(supervision, "remind_unaccepted", side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                check_agent_acceptance()
        self.assertEqual(CoordinatorRun.objects.get(name=job.name).finished_at, before)

    def test_daily_schedule_local_time_and_same_day_replay(self):
        from .models import CoordinatorRun

        call_command("setup_pult_periodic_tasks", coordinator_only=True, verbosity=0)
        entry = PeriodicTask.objects.get(name="coordinator_daily")
        schedule = entry.crontab.schedule
        due = timezone.localtime(self.now).replace(hour=17, minute=30, second=0, microsecond=0)
        previous = due - timedelta(days=1)
        schedule.nowfun = lambda: due - timedelta(seconds=1)
        self.assertFalse(schedule.is_due(previous).is_due)
        schedule.nowfun = lambda: due
        self.assertTrue(schedule.is_due(previous).is_due)
        with patch("django.utils.timezone.now", return_value=due), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(coordinator_digest(), "reported")
            self.assertEqual(coordinator_digest(), "skipped: already reported")
        self.notify.assert_called_once()
        self.assertEqual(CoordinatorRun.objects.get(name=entry.name).finished_at, due)

    def test_daily_control_registers_dispatcher_without_other_workflows(self):
        call_command("setup_pult_periodic_tasks", daily_control=True, verbosity=0)
        jobs = PeriodicTask.objects.filter(enabled=True).select_related("crontab")
        self.assertEqual({j.name: (j.crontab.hour, j.crontab.minute) for j in jobs}, {
            "coordinator_acceptance": ("*", "*"), "coordinator_daily": ("17", "30"),
            "pult_pending_decisions_digest": ("8", "30"), "pult_morning_tasks": ("9", "0"),
            "pult_task_alarms": ("10", "0"), "pult_daily_report_reminder": ("19", "30"),
        })

    def test_schedules_are_idempotent(self):
        for _ in range(2):
            call_command("setup_pult_periodic_tasks", verbosity=0)
        qs = PeriodicTask.objects.filter(name__startswith="coordinator_", enabled=True)
        self.assertEqual(qs.count(), 2)
        self.assertEqual(qs.get(name="coordinator_acceptance").crontab.minute, "*")
        daily = qs.get(name="coordinator_daily").crontab
        self.assertEqual((daily.hour, daily.minute), ("17", "30"))
        reminder = PeriodicTask.objects.get(name="pult_daily_report_reminder").crontab
        self.assertEqual((reminder.hour, reminder.minute), ("19", "30"))

    def test_managers_can_read_but_cannot_confirm_agent_actions(self):
        self.boss.role = User.Role.MANAGER
        self.boss.save(update_fields=["role"])
        from . import control, orchestrator, secretary, supply
        from .models import KpiPublication

        req = SupplyRequest.objects.create(number=7, requested_by=self.owner, text="Paper", amount=1000)
        self.assertFalse(supply.open_requests(self.boss)[0].buttons)
        self.assertTrue(supply.open_requests(self.owner)[0].buttons)
        supply.decide(self.boss, "zr:ok:7")
        req.refresh_from_db()
        self.assertEqual(req.status, SupplyRequest.Status.NEW)
        with patch("apps.pult.dispatcher.leaderboard", return_value=[
                dict(place=1, name="One", points=4, cat="A", bonus=0.1, tasks=1, user=str(self.owner.pk))]):
            self.assertFalse(control.kpi_approval(self.boss).buttons)
            self.assertTrue(control.kpi_approval(self.owner).buttons)
            control.publish_kpi(self.boss, "kp:ok:2025-01")
            self.assertFalse(KpiPublication.objects.exists())
        proposal = PendingAction.objects.create(user=self.boss, kind="project_operation")
        orchestrator.confirm(self.boss, f"ag:ok:{proposal.pk}")
        proposal.refresh_from_db()
        self.assertIsNone(proposal.done_at)
        User.objects.filter(pk=self.boss.pk).update(telegram_chat_id="101")
        User.objects.filter(pk=self.owner.pk).update(telegram_chat_id="102")
        self.assertEqual([u.pk for u in secretary.signers()], [self.owner.pk])
