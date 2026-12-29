"""Pult eslatmalari (Celery Beat): kunlik hisobot va qaror kutayotganlar.

Ikkala vazifa ham kun davomida qayta ishga tushsa, bir kishiga bir kunda bitta
xabar yuboradi (sarlavha + sana bo'yicha tekshiriladi).
"""
from collections import defaultdict
from datetime import timedelta

from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from apps.projects.permissions import visible_projects_for
from apps.tasks.permissions import resolve_reviewer

from .models import ProgressReport, TaskWorkflow
from .models import WorkflowStatus as WS
from .dispatcher import ask_daily_reports, deliver_assignment, send_alarms
from .services import ACTIVE, BOSS, GIP, WorkCalendar, can_approve, effective_status, pult_role, today, plan_date

REPORT_TITLE = "Пульт: отметьте процент за сегодня"
DIGEST_TITLE = "Ertalabki hisobot · Vazifalar"
PENDING = (WS.DRAFT, WS.DAYS_PROPOSED, WS.APPROVAL, WS.REVIEW, WS.QUESTION)
PENDING_TEXT = {
    WS.DRAFT: "texnik topshiriq", WS.DAYS_PROPOSED: "muddat", WS.APPROVAL: "kelishuv",
    WS.REVIEW: "ish qabuli", WS.QUESTION: "savollar",
}


def _sent_today(user, title):
    # Sana emas, oxirgi 20 soat: kun chegarasidagi vaqt mintaqasi farqlari ikkinchi xabarga olib kelmaydi.
    since = timezone.now() - timedelta(hours=20)
    return Notification.objects.filter(user=user, title=title, created_at__gte=since).exists()


def _plural(n, one, few, many):
    n100, n10 = abs(n) % 100, abs(n) % 10
    if 10 < n100 < 20:
        return many
    return one if n10 == 1 else few if 1 < n10 < 5 else many


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_approval_request(self, workflow_id, token, user_id, start=0):
    from apps.telegram_bot.services import chat_language, send_message
    from .approvals import messages, pending, recipients

    wf = pending(workflow_id, token)
    if not wf:
        return False
    user = recipients(wf.task).filter(pk=user_id).first()
    if not user or not user.telegram_chat_id.isdecimal():
        return False
    prefs = getattr(user, "notification_preference", None)
    if prefs and not prefs.allows_channel("approval", "telegram"):
        return False
    parts = messages(wf, user, chat_language(user.telegram_chat_id))
    for index, (text, buttons) in enumerate(parts):
        if index < start:
            continue
        if index > start and not pending(workflow_id, token):
            return False
        if not send_message(user.telegram_chat_id, text, parse_mode=None, buttons=buttons):
            raise self.retry(args=(workflow_id, token, user_id, index),
                             exc=RuntimeError(f"Approval delivery failed for task {wf.number}"))
    return True


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def dispatch_assignment(self, workflow_id, user_id, morning=None):
    result = deliver_assignment(workflow_id, user_id, morning)
    if result is False:
        raise self.retry(exc=RuntimeError(f"Telegram delivery failed for workflow {workflow_id}"))
    return bool(result)


@shared_task
def remind_morning_tasks():
    """Daily, including weekends. Jobs recheck permissions and today's delivery marker."""
    day = today()
    workflows = TaskWorkflow.objects.filter(
        task__assignee__is_active=True, task__assignee__telegram_chat_id__isnull=False,
    ).exclude(task__assignee__telegram_chat_id="").exclude(
        telegram_reminded_on=day).select_related("task", "task__assignee__notification_preference")
    queued = 0
    for wf in workflows.iterator():
        if effective_status(wf.task, wf) not in (WS.NEW, *ACTIVE):
            continue
        prefs = getattr(wf.task.assignee, "notification_preference", None)
        if prefs and not prefs.allows_channel("deadline", "telegram"):
            continue
        dispatch_assignment.delay(wf.pk, str(wf.task.assignee_id), day.isoformat())
        queued += 1
    return queued


@shared_task
def remind_daily_reports():
    """Ish kuni oxirida: faol vazifasi bor, lekin bugun foiz belgilamagan ijrochilarga."""
    day = today()
    if not WorkCalendar().is_work(day):
        return 0
    active = (TaskWorkflow.objects.filter(status__in=ACTIVE, start_date__lte=day, task__assignee__isnull=False)
              .select_related("task", "task__assignee"))
    reported = set(ProgressReport.objects.filter(date=day, status="").values_list("task_id", flat=True))
    missing = defaultdict(list)
    for wf in active:
        if effective_status(wf.task, wf) in ACTIVE and wf.task_id not in reported:
            missing[wf.task.assignee].append(wf)
    sent = 0
    for user, wfs in missing.items():
        if not user.is_active or _sent_today(user, REPORT_TITLE):
            continue
        names = "; ".join(f"№{wf.number} {wf.task.title}" for wf in wfs[:5]) + ("…" if len(wfs) > 5 else "")
        # Telegram'i ulanganlarga — har vazifa alohida, foiz tugmalari bilan (dispatcher).
        notify_user(user, "task", REPORT_TITLE,
                    f"{len(wfs)} {_plural(len(wfs), 'задача', 'задачи', 'задач')} без отчёта: {names}. "
                    "Откройте «Моя работа» и нажмите «Отправить отчёт».", link="/pult/",
                    send_telegram=not user.telegram_chat_id)
        if user.telegram_chat_id:
            ask_daily_reports(user, wfs)
        sent += 1
    return sent


def _candidates(pending_tasks):
    """Qaror qabul qila oladigan barcha odamlar: rahbarlar, ГИПлар, tekshiruvchilar va mualliflar."""
    ids = set()
    for wf in pending_tasks:
        ids.add(wf.task.creator_id)
        reviewer = resolve_reviewer(wf.task)
        if reviewer is not None:
            ids.add(reviewer.pk)
    q = Q(pk__in=ids) | Q(is_superuser=True) | Q(role__in=(User.Role.ADMIN, User.Role.MANAGER, User.Role.GIP, User.Role.GIP_ASSISTANT))
    return User.objects.filter(q, is_active=True).distinct()


def task_summary(day, *, evening=False):
    """Do not count paused approvals as overdue work."""
    stats = defaultdict(int)
    overdue = []
    reported = set(ProgressReport.objects.filter(date=day, status="").values_list("task_id", flat=True))
    tasks = TaskWorkflow.objects.select_related("task__assignee").exclude(status=WS.CANCELLED)
    for wf in tasks.iterator():
        status = effective_status(wf.task, wf)
        if status == WS.ACCEPTED:
            stats["done"] += int(wf.finished_at == day)
            continue
        stats["open"] += 1
        if status in PENDING:
            stats["decision"] += 1
        if status == WS.APPROVAL:
            stats["paused"] += 1
            continue
        due = plan_date(wf.task, wf)
        if due and due < day:
            who = wf.task.assignee
            overdue.append((due, wf.number, (who.full_name or who.email)[:48] if who else "—"))
        if due == day:
            stats["due"] += 1
        if status in ACTIVE and wf.start_date and wf.start_date <= day and wf.task.assignee_id:
            stats["missing"] += int(wf.task_id not in reported)
    lines = [f"Vazifalar · ochiq {stats['open']}, bugun muddat {stats['due']}, kechikkan {len(overdue)}",
             f"Qaror kutilmoqda {stats['decision']}, shundan kelishuvda {stats['paused']}"]
    if evening:
        lines.append(f"Bugun qabul qilingan {stats['done']}, hisobot kiritilmagan {stats['missing']}")
    for due, number, who in sorted(overdue)[:5]:
        lines.append(f"#{number} · {who} · {(day - due).days} kun kechikdi")
    return "\n".join(lines)


@shared_task
def digest_pending_decisions():
    """Ertalab: har bir ГИП/rahbarga uning qarorini kutayotgan vazifalar soni."""
    if not WorkCalendar().is_work(today()):
        return 0
    pending = [
        wf for wf in TaskWorkflow.objects.filter(status__in=PENDING).select_related(
            "task", "task__project", "task__creator", "task__reviewer", "task__section__gip", "task__section__sub_object__gip")
        if effective_status(wf.task, wf) in PENDING
    ]
    summary = task_summary(today())
    sent = 0
    for user in _candidates(pending):
        role = pult_role(user)
        if role is None or _sent_today(user, DIGEST_TITLE):
            continue
        visible = None if role == BOSS else set(visible_projects_for(user).values_list("pk", flat=True))
        counts = defaultdict(int)
        for wf in pending:
            if can_approve(user, wf.task, wf, visible if role == GIP else None):
                counts[effective_status(wf.task, wf)] += 1
        if not counts and role != BOSS:
            continue
        total = sum(counts.values())
        parts = ", ".join(f"{PENDING_TEXT[s]}: {n}" for s, n in counts.items())
        text = f"Qaroringiz kutilmoqda · {total} · {parts}" if total else ""
        if role == BOSS:
            text = (summary + "\n" + text).strip()
        notify_user(user, "approval", DIGEST_TITLE, text, link="/tasks/")
        sent += 1
    return sent


@shared_task
def send_task_alarms():
    """Ertalab: orqada qolgan vazifalar bo'yicha ijrochilarga trevoga (dispatcher)."""
    return send_alarms()


# ---------------------------------------------------------------- «Финансы GASTEC 2026» (sheets.py)

def _sheet_failed(numbers, exc):
    from .sheets import error_text

    title = "Финансы: таблица не обновлена"
    text = f"Операции №{', '.join(map(str, numbers))}: {error_text(exc)}. Повторите позже или проверьте таблицу."
    for user in User.objects.filter(is_active=True, role__in=(User.Role.ADMIN, User.Role.MANAGER)):
        notify_user(user, "finance", title, text, link="/pult/?tab=finance")


@shared_task(bind=True, max_retries=3, default_retry_delay=120)
def sync_finance_sheet(self, numbers):
    """Yangi operatsiyalar Google-jadvalga (ТЗ: deньги одной фразой -> строка в «Финансы GASTEC 2026»)."""
    from . import sheets

    try:
        return sheets.append_operations(numbers)
    except Exception as exc:
        if self.request.retries >= self.max_retries or self.request.is_eager:
            _sheet_failed(numbers, exc)
            return 0
        raise self.retry(exc=exc)


@shared_task(bind=True, max_retries=3, default_retry_delay=120)
def cancel_in_finance_sheet(self, numbers):
    from . import sheets

    try:
        return sheets.mark_cancelled(numbers)
    except Exception as exc:
        if self.request.retries >= self.max_retries or self.request.is_eager:
            _sheet_failed(numbers, exc)
            return 0
        raise self.retry(exc=exc)
