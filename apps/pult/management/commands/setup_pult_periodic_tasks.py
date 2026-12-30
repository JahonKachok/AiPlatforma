from django_celery_beat.models import CrontabSchedule, PeriodicTask

from django.conf import settings
from django.core.management.base import BaseCommand

# Ertalabki eslatma har kuni yuboriladi. Hisobot so‘rovi ish kalendariga bog‘liq.
TASKS = [
    ("office_requests", "apps.ai_agents.tasks.office_digest", "0", "10", "har kuni 10:00"),
    ("composition_review", "apps.ai_agents.tasks.compare_project_plans", "0", "9", "dushanba 09:00", "*", "1"),
    ("kpi_review", "apps.ai_agents.tasks.weekly_kpi", "15", "9", "dushanba 09:15", "*", "1"),
    ("archive_review", "apps.ai_agents.tasks.audit_archive", "0", "16", "juma 16:00", "*", "5"),
    ("office_payment_reminders", "apps.ai_agents.tasks.remind_office_payments", "0", "10", "har kuni 10:00"),
    ("coordinator_acceptance", "apps.ai_agents.tasks.check_agent_acceptance", "*", "*", "har daqiqada"),
    ("tkp_submission_deadlines", "apps.ai_agents.tasks.remind_tkp_deadlines", "0", "9", "har kuni 09:00"),
    ("coordinator_daily", "apps.ai_agents.tasks.coordinator_digest", "30", "17", "har kuni 17:30"),
    ("pult_morning_tasks", "apps.pult.tasks.remind_morning_tasks", "0", "9", "har kuni 09:00"),
    ("pult_daily_report_reminder", "apps.pult.tasks.remind_daily_reports", "30", "19", "har kuni 19:30"),
    ("pult_pending_decisions_digest", "apps.pult.tasks.digest_pending_decisions", "30", "8", "har kuni 08:30"),
    ("pult_task_alarms", "apps.pult.tasks.send_task_alarms", "0", "10", "har kuni 10:00"),
    # KPI-analitik: o'tgan oy reytingi rahbarga tasdiqlash uchun (har oyning 1-kuni).
    ("pult_kpi_month_approval", "apps.ai_agents.tasks.ask_kpi_approval", "30", "9", "har oyning 1-kuni 09:30", "1"),
]


class Command(BaseCommand):
    help = "Pult eslatmalarini (kunlik hisobot, qaror kutayotganlar, trevoga) Celery Beat'da idempotent ro'yxatdan o'tkazadi."

    def add_arguments(self, parser):
        scope = parser.add_mutually_exclusive_group()
        scope.add_argument("--coordinator-only", action="store_true",
                           help="Faqat Koordinatorning qabul nazorati va kunlik hisobotini sozlash.")
        scope.add_argument("--daily-control", action="store_true",
                           help="Koordinator va Dispetcherning kundalik nazoratini sozlash.")

    def handle(self, *args, **options):
        for name, task_path, minute, hour, label, *day in TASKS:
            if options["coordinator_only"] and not name.startswith("coordinator_"):
                continue
            if options["daily_control"] and not (name.startswith("coordinator_") or task_path.startswith("apps.pult.tasks.")):
                continue
            schedule, _created = CrontabSchedule.objects.get_or_create(
                minute=minute, hour=hour, day_of_week=day[1] if len(day) > 1 else "*", day_of_month=day[0] if day else "*", month_of_year="*",
                timezone=settings.TIME_ZONE,
            )
            task, created = PeriodicTask.objects.update_or_create(
                name=name,
                defaults={"crontab": schedule, "interval": None, "task": task_path, "enabled": True},
            )
            verb = "Created" if created else "Updated"
            self.stdout.write(self.style.SUCCESS(f"{verb} periodic task '{task.name}' ({label}, {settings.TIME_ZONE})."))
