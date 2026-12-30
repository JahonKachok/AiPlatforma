import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def check_agent_acceptance():
    from .models import CoordinatorRun
    from .supervision import remind_unaccepted

    count = remind_unaccepted()
    CoordinatorRun.objects.update_or_create(name="coordinator_acceptance", defaults={"result": str(count)})
    return count


@shared_task
def coordinator_digest():
    from .models import CoordinatorRun
    from .supervision import daily_digest

    result = daily_digest()
    CoordinatorRun.objects.update_or_create(name="coordinator_daily", defaults={"result": result})
    return result


@shared_task(bind=True, max_retries=3, default_retry_delay=300)
def run_deadline_agent(self):
    """Kunlik AI muddat-nazorati agenti: kechikkan/yaqinlashgan vazifalarni
    tahlil qilib, admin va rahbarlarga hisobot yuboradi."""
    from .supervision import report_recipients
    from apps.notifications.services import notify_user

    from . import services

    try:
        report = services.run_deadline_agent()
    except Exception as exc:
        logger.exception("AI muddat agenti chaqiruvida xato")
        raise self.retry(exc=exc)

    if not report:
        return "skipped: nothing to report"

    recipients = report_recipients()
    for user in recipients:
        notify_user(user, "deadline", "AI: Muddatlar bo'yicha kunlik hisobot", report, link="/tasks/")
    return f"sent to {recipients.count()} recipients"


@shared_task
def remind_office_payments():
    """Zavxoz: takrorlanuvchi ofis to'lovlari (ijara, maosh, kommunal, soliq)
    navbatdagi sanasidan 14 va 3 kun oldin va o'sha kuni moliya rollariga eslatma."""
    from .zavxoz import send_payment_reminders

    return send_payment_reminders()


@shared_task
def ask_kpi_approval():
    """KPI-analitik: o'tgan oy reytingini rahbarga «Tasdiqlash va e'lon qilish»
    tugmasi bilan yuboradi (ТЗ: «KPI утверждает только руководитель»)."""
    from .control import ask_kpi_approval as run

    return run()


@shared_task
def remind_tkp_deadlines():
    from .tkp import remind
    return remind()


@shared_task
def compare_project_plans():
    from .reviews import plan_review

    return plan_review()


@shared_task
def weekly_kpi():
    from .reviews import kpi_review

    return kpi_review()


@shared_task
def audit_archive():
    from .reviews import archive_review

    return archive_review()


@shared_task
def office_digest():
    from .supply import daily_digest

    return daily_digest()
