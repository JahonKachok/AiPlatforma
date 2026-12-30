"""Koordinator kartochkalarining qabul va yakun holati."""
from datetime import timedelta
from functools import partial

from django.conf import settings
from django.db import transaction
from django.db.models import Case, Count, Q, Value, When
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, approval_admins
from apps.notifications.services import notify_user
from apps.worker.models import JobStatus

from . import journal
from .coordinator import RUN_TIMEOUT
from .models import AgentAction, AgentAssignment, PendingAction, SupplyRequest
from .monitoring import AGENT_NAMES
from .orchestrator import PENDING_TTL

ACCEPT_WITHIN = timedelta(minutes=15)
STATES = {
    "unknown": "Agent kerak",
    "waiting": "Qabul kutilmoqda",
    "late": "Qabul kechikdi",
    "running": "Jarayonda",
    "done": "Yakunlangan",
    "error": "Xatolik",
}


def tracked(items, now):
    # For file jobs the assignment's finished_at marks handoff, not completion.
    # A retry after a worker claim must not restart the acceptance timer.
    return items.annotate(state=Case(
        When(job__status=JobStatus.DONE, then=Value("done")),
        When(job__status=JobStatus.ERROR, then=Value("error")),
        When(Q(job__status=JobStatus.RUNNING) | Q(job__attempts__gt=0), then=Value("running")),
        When(job__isnull=True, finished_at__isnull=False, then=Value("done")),
        When(job__isnull=True, started_at__gt=now - RUN_TIMEOUT, then=Value("running")),
        When(agent="", then=Value("unknown")),
        When(assigned_at__lte=now - ACCEPT_WITHIN, then=Value("late")),
        default=Value("waiting"),
    )).annotate(overdue=Q(due_at__lte=now, due_at__isnull=False) & ~Q(state="done"))


def counts(items):
    return dict(items.order_by().values_list("state").annotate(total=Count("pk")))


def schedule_status(now):
    """Beat navbatga qo‘ygan vaqtni vazifa tugagan vaqtdan ajratamiz."""
    from django_celery_beat.models import PeriodicTask
    from .models import CoordinatorRun

    jobs = {job.name: job for job in PeriodicTask.objects.filter(
        name__in=("coordinator_acceptance", "coordinator_daily"), enabled=True
    ).select_related("crontab")}
    runs = CoordinatorRun.objects.in_bulk(jobs)
    rows = []
    for name, label in (("coordinator_acceptance", "Qabul nazorati"), ("coordinator_daily", "Kunlik hisobot")):
        job = jobs.get(name)
        if not job or not job.crontab:
            rows.append({"label": label, "status": "Jadval o‘chirilgan yoki sozlanmagan", "warning": True})
            continue
        status = "Har daqiqada" if name == "coordinator_acceptance" else f"{job.crontab.hour}:{job.crontab.minute}"
        delay = timedelta(minutes=3) if name == "coordinator_acceptance" else timedelta(days=1, minutes=5)
        run = runs.get(name)
        warning = not run or now - run.finished_at > delay
        if job.last_run_at:
            status += f" · oxirgi navbatga qo‘yish {timezone.localtime(job.last_run_at):%d.%m %H:%M}"
            if now - job.last_run_at > delay:
                status += " · rejalashtiruvchini tekshiring"
                warning = True
            elif not run or job.last_run_at - run.finished_at > timedelta(minutes=3):
                status += " · bajarilishini tekshiring"
                warning = True
        else:
            status += " · birinchi ishga tushirish kutilmoqda"
        if run:
            status += f" · bajarildi {timezone.localtime(run.finished_at):%d.%m %H:%M}"
            if name == "coordinator_acceptance":
                status += f" · kechikkan qabul bo‘yicha eslatmalar: {run.result}"
            else:
                status += " · " + {
                    "reported": "hisobot tayyorlandi",
                    "skipped: already reported": "bugungi hisobot avval tayyorlangan",
                    "skipped: no director": "hisobot oluvchi topilmadi",
                }.get(run.result, run.result)
                warning |= run.result == "skipped: no director"
        rows.append({"label": label, "status": status, "warning": warning})
    return rows


def report_recipients():
    email = settings.GASTEC_DIRECTOR_EMAIL.strip()
    if email:
        selected = User.objects.filter(is_active=True, email__iexact=email,
                                       role__in=(User.Role.ADMIN, User.Role.MANAGER))
        if selected.exists():
            return selected
    return approval_admins()


def _notify(user, title, text, link=None):
    transaction.on_commit(partial(notify_user, user, "deadline", title, text, link=link), robust=True)


def remind_unaccepted():
    now = timezone.now()
    recipients = list(report_recipients())
    late = tracked(AgentAssignment.objects.filter(
        reminded_at=None, assigned_at__lte=now - ACCEPT_WITHIN,
    ), now).filter(state="late")
    total = 0
    for pk in list(late.values_list("pk", flat=True)):
        with transaction.atomic():
            item = late.select_for_update(of=("self",)).select_related("owner").filter(pk=pk).first()
            if not item:
                continue
            if item.job_id:
                job = item.job
                if job.status != JobStatus.QUEUED or job.attempts:
                    continue
            if not AgentAssignment.objects.filter(pk=pk, reminded_at=None, assigned_at=item.assigned_at).update(
                    reminded_at=now):
                continue
            title = f"Koordinator · #{pk} · Qabul kechikdi"
            agent = AGENT_NAMES.get(item.agent, item.agent)
            elapsed = int((now - item.assigned_at).total_seconds() // 60)
            text = f"{agent} · {elapsed} daqiqadan beri qabul qilinmadi."
            advice = ("Ishchi kompyuter ulanishini va fayllar navbatini tekshiring." if item.job_id else
                      "Kartochkani ochib, ishni boshlang yoki boshqa agentni tanlang.")
            if item.owner.is_active and (item.owner.is_superuser or item.owner.role in (User.Role.ADMIN, User.Role.MANAGER)):
                link = reverse("ai_agents:coordinator") + f"?card={pk}#task-{pk}"
                _notify(item.owner, title, f"{text}\n{advice}", link)
            for boss in recipients:
                if boss.pk == item.owner_id:
                    continue
                # The director gets metadata only. Another user's private card stays private.
                _notify(boss, title, f"{text}\nTopshiriq egasi — {item.owner.full_name or item.owner.email}.")
            journal.record(item.owner, item.agent, "acceptance_late", f"#{pk} · {text}")
            total += 1
    return total


def daily_digest():
    results = [_daily_for(user) for user in report_recipients()]
    if not results:
        return "skipped: no director"
    return "reported" if "reported" in results else "skipped: already reported"


@transaction.atomic
def _daily_for(boss):
    from apps.pult.tasks import task_summary
    now = timezone.now()
    day = timezone.localdate(now)
    boss = User.objects.select_for_update().get(pk=boss.pk)
    if AgentAction.objects.filter(user=boss, agent="coordinator", action="daily_digest",
                                  created_at__date=day).exists():
        return "skipped: already reported"
    items = tracked(AgentAssignment.objects.all(), now)
    closed_today = Q(job__finished_at__date=day) | Q(job__isnull=True, finished_at__date=day)
    snapshot = items.exclude(Q(state="done") & ~closed_today)
    totals = counts(snapshot)
    open_count = sum(n for key, n in totals.items() if key != "done")
    lines = [f"Ochiq — {open_count}", f"Bugun yakunlangan — {totals.get('done', 0)}"]
    overdue = snapshot.filter(overdue=True).order_by("due_at", "pk")
    total_due = overdue.count()
    if total_due:
        ids = ", ".join(f"#{pk}" for pk in overdue.values_list("pk", flat=True)[:5])
        lines.append(f"Bajarish muddati o‘tdi — {total_due} · {ids}")
    for key in ("late", "unknown", "error", "waiting", "running"):
        n = totals.get(key, 0)
        label = f"{STATES[key]} — {n}"
        if n and key in ("late", "unknown", "error"):
            ids = snapshot.filter(state=key).order_by("assigned_at").values_list("pk", flat=True)[:5]
            label += " · " + ", ".join(f"#{pk}" for pk in ids)
            if n > 5:
                label += f" (+{n - 5})"
        lines.append(label)
    pending = PendingAction.objects.filter(user=boss, done_at=None, created_at__gte=now - PENDING_TTL)
    proposals = pending.filter(kind__in=("task_create", "task_status")).count()
    finance = pending.filter(kind__in=("project_operation", "office_expense")).count()
    supplies = SupplyRequest.objects.filter(status=SupplyRequest.Status.NEW).count()
    lines.append(f"Qaror kutilmoqda · vazifalar {proposals}, moliya {finance}, xaridlar {supplies}")
    lines.append(task_summary(day, evening=True))
    text = "\n".join(lines)
    AgentAction.objects.create(user=boss, agent="coordinator", action="daily_digest", summary=text[:500])
    _notify(boss, f"Koordinator · {day:%d.%m.%Y} · Kunlik hisobot", text)
    return "reported"
