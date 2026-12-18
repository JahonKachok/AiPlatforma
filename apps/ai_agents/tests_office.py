import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from . import virtual_office as office
from .models import OfficeResult, OfficeTask


class OfficeConcurrencyTests(TestCase):
    def setUp(self):
        self.task = OfficeTask.objects.create(employee_id="sales", brief="Test")
        self.result = OfficeResult.objects.create(task=self.task, body="Original")
        generator = patch.object(office, "generate_text", return_value="AI")
        self.generate = generator.start()
        self.addCleanup(generator.stop)

    def test_same_clock_tick_rejects_stale_copy(self):
        with patch.object(timezone, "now", return_value=self.result.updated_at):
            self.assertEqual(office.replace_result(self.result, "First"), 1)
            self.assertEqual(office.replace_result(self.result, "Stale"), 0)
        self.result.refresh_from_db()
        self.assertEqual(self.result.body, "First")

    def test_regeneration_with_clock_rollback(self):
        before = self.result.updated_at
        with patch.object(timezone, "now", return_value=before - timedelta(seconds=1)):
            office.run_task(self.task.pk)
        self.result.refresh_from_db()
        self.assertGreater(self.result.updated_at, before)
        self.assertEqual(self.result.body, "AI")

    def test_edit_during_generation_wins(self):
        def edit(task):
            office.replace_result(self.result, "Manual")
            return "AI"

        self.generate.side_effect = edit
        office.run_task(self.task.pk)
        self.result.refresh_from_db()
        self.assertEqual(self.result.body, "Manual")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "ready")
        self.assertIsNone(self.task.run_token)

    def test_active_run_blocks_duplicate_call(self):
        OfficeTask.objects.update(run_token=uuid.uuid4(), started_at=timezone.now())
        office.run_task(self.task.pk)
        self.generate.assert_not_called()

    def test_expired_run_can_be_retried(self):
        OfficeTask.objects.update(run_token=uuid.uuid4(),
                                  started_at=timezone.now() - office.LEASE - timedelta(seconds=1))
        office.run_task(self.task.pk)
        self.generate.assert_called_once()
        self.result.refresh_from_db()
        self.assertEqual(self.result.body, "AI")

    def test_late_response_cannot_replace_new_run(self):
        token = uuid.uuid4()

        def reclaim(task):
            OfficeTask.objects.filter(pk=task.pk).update(run_token=token)
            return "Late"

        self.generate.side_effect = reclaim
        office.run_task(self.task.pk)
        self.task.refresh_from_db()
        self.assertEqual(self.task.run_token, token)
        self.result.refresh_from_db()
        self.assertEqual(self.result.body, "Original")

    def test_timeout_preserves_previous_result_and_allows_retry(self):
        self.generate.side_effect = [TimeoutError(), "Retry"]
        office.run_task(self.task.pk)
        self.result.refresh_from_db()
        self.assertEqual(self.result.body, "Original")
        office.run_task(self.task.pk)
        self.result.refresh_from_db()
        self.assertEqual(self.result.body, "Retry")
