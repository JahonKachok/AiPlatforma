"""Telegram orqali platformani boshqarish: rahbar va xodim ekranlari.

Bot jarayoni bu funksiyalarni ``sync_to_async`` bilan chaqiradi; har biri
``[Reply, ...]`` qaytaradi (bir nechta xabar — har vazifa o'z tugmalari bilan).

  /load    — rahbar: xodimlar yuklamasi, foiz, trevogalar (ТЗ: «загрузка на одном экране»)
  /review  — tasdiqlovchi: tekshiruv va muddat kelishuvidagi vazifalar (✅ / 🔁 доработка)
  /tasks   — xodim: o'z vazifalari, foiz tugmalari
  /finance — rahbar: qoldiq, oy aylanmasi, shartnomalar
  /zavxoz  — to'lovlar kalendari va zayavkalar
  /jobs    — ishchi kompyuter navbati (tarjima, PDF, ГОСТ, normokontrol)
  /journal — agent jurnali va orqaga qaytarish (journal.py)
  KPI e'loni — oy yakunida rahbar tasdiqlaydi, hammaga yuboriladi.
"""
from datetime import date, timedelta
from html import escape

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import can_confirm
from apps.telegram_bot.texts import t

from . import journal
from .orchestrator import Reply, _fmt


def _boss(user):
    from apps.pult.services import is_boss

    return user is not None and is_boss(user)


# ---------------------------------------------------------------- vazifalar

def load_view(user, lang="uz", *, project=None):
    """Rahbar: har xodim bo'yicha faol vazifalar, o'rtacha foiz, trevogalar."""
    from apps.pult.dispatcher import alarm_level
    from apps.pult.models import PultSettings, TaskWorkflow
    from apps.pult.services import ACTIVE, effective_status

    if not _boss(user):
        return [Reply(t("ctl.boss_only", lang))]
    settings = PultSettings.load()
    people = {}
    workflows = TaskWorkflow.objects.all()
    if project:
        workflows = workflows.filter(task__project=project)
    for wf in (workflows.filter(status__in=ACTIVE, task__assignee__isnull=False)
               .select_related("task", "task__assignee")):
        if effective_status(wf.task, wf) not in ACTIVE:
            continue
        level, _metrics = alarm_level(wf.task, wf, settings)
        row = people.setdefault(wf.task.assignee.full_name or wf.task.assignee.email, [0, 0.0, 0, 0])
        row[0] += 1
        row[1] += wf.done
        row[2] += level == 70
        row[3] += level == 50
    waiting = workflows.filter(status__in=("На проверке", "На согласовании")).count()
    if not people:
        return [Reply(t("ctl.load_empty", lang, waiting=waiting))]
    lines = [t("ctl.load_head", lang, people=len(people), tasks=sum(r[0] for r in people.values()), waiting=waiting)]
    for name, (n, done, red, yellow) in sorted(people.items(), key=lambda kv: (-kv[1][2], -kv[1][3], -kv[1][0])):
        marks = ("🔴" * min(red, 3)) + ("🟡" * min(yellow, 3))
        lines.append(f"• {escape(name[:40], quote=False)}: {n} · {round(done / n * 100)}% {marks}")
    lines.append(t("ctl.load_legend", lang))
    buttons = [[(t("ctl.btn_review", lang), "ct:review"), (t("ctl.btn_kpi", lang), "ct:kpi")]]
    return [Reply("\n".join(lines), buttons, html=True)]


def review_view(user, lang="uz"):
    """Tasdiqlovchi: qaror kutayotgan vazifalar — har biri tugmalari bilan."""
    from apps.pult.approvals import messages
    from apps.pult.dispatcher import review_buttons
    from apps.pult.models import TaskWorkflow, WorkflowStatus as WS
    from apps.pult.services import effective_status

    if not can_confirm(user):
        return [Reply(t("ctl.review_empty", lang))]
    out = []
    for wf in (TaskWorkflow.objects.filter(status__in=(WS.REVIEW, WS.DAYS_PROPOSED, WS.APPROVAL))
               .select_related("task", "task__assignee", "task__project").order_by("updated_at")):
        if len(out) >= 10:
            break
        status = effective_status(wf.task, wf)
        if status == WS.APPROVAL:
            if (user.telegram_chat_id or "").isdecimal():
                out.extend(Reply(text, keyboard) for text, keyboard in messages(wf, user, lang))
            continue
        if status not in ("На проверке", "На согласовании"):
            continue
        who = wf.task.assignee.full_name if wf.task.assignee else "—"
        extra = ""
        if status == "На согласовании":
            extra = t("ctl.terms", lang, days=wf.days or "—", amount=_fmt(wf.amount or 0, "UZS"))
        out.append(Reply(t("ctl.review_item", lang, n=wf.number, title=wf.task.title, project=wf.task.project.name,
                           who=who, status=status) + extra, review_buttons(wf, user) or []))
    return out or [Reply(t("ctl.review_empty", lang))]


def my_tasks(user, lang="uz"):
    """New offers stay accessible even if the initial message was missed."""
    from apps.pult.dispatcher import active_for, assignment_reply, percent_buttons
    from apps.pult.models import TaskWorkflow, WorkflowStatus
    from apps.pult.services import effective_status, plan_date

    workflows = active_for(user)
    out = []
    offers = TaskWorkflow.objects.filter(task__assignee=user, status=WorkflowStatus.NEW).select_related(
        "task", "task__project").order_by("-number")
    for wf in offers[:10]:
        if effective_status(wf.task, wf) == WorkflowStatus.NEW:
            offer = assignment_reply(wf, user, lang)
            out.append(Reply(offer.text, offer.buttons))
    for wf in workflows[:10]:
        plan = plan_date(wf.task, wf)
        out.append(Reply(t("ctl.task_item", lang, n=wf.number, title=wf.task.title, project=wf.task.project.name,
                           status=wf.status, pct=round(wf.done * 100), plan=plan.strftime("%d.%m.%Y") if plan else "—"),
                         percent_buttons(wf, user)))
    return out or [Reply(t("pd.no_active", lang))]


# ---------------------------------------------------------------- moliya va zavxoz

def finance_view(user, lang="uz"):
    from apps.finance.models import FinancialRecord, RecordStatus
    from apps.pult.finance import summary_json, usd_rate

    if not _boss(user):
        return [Reply(t("ag.finance_denied", lang))]
    rate = usd_rate()
    home, _months, contracts = summary_json(rate)
    start = timezone.localdate().replace(day=1)
    month = {}
    for r in FinancialRecord.objects.filter(date__gte=start).exclude(status=RecordStatus.CANCELLED):
        key = ("in" if r.signed_amount > 0 else "out", r.currency)
        month[key] = month.get(key, 0) + abs(r.amount)

    def money(direction):
        return ", ".join(_fmt(v, cur) for (d, cur), v in sorted(month.items()) if d == direction) or "0"

    owed = sum(max(0, c["restUsd"] or 0) for c in contracts if c["side"] == "Исполнитель" and c["status"] == "Открыт")
    expected = sum(max(0, c["restUsd"] or 0) for c in contracts if c["side"] == "Заказчик" and c["status"] == "Открыт")
    text = t("ctl.finance", lang, uzs=_fmt(home["uzs"], "UZS"), usd=_fmt(home["usd"], "USD"),
             total=_fmt(home["totalUsd"], "USD"), month_in=money("in"), month_out=money("out"),
             expected=_fmt(expected, "USD"), owed=_fmt(owed, "USD"), rate=f"{rate:,.0f}".replace(",", " ") if rate else "—")
    return [Reply(text, [[(t("ctl.btn_zavxoz", lang), "ct:zavxoz"), (t("ctl.btn_journal", lang), "ct:journal")]])]


def zavxoz_view(user, lang="uz"):
    from .supply import open_requests
    from .zavxoz import upcoming

    out = []
    if _boss(user):
        rows = upcoming()
        lines = [t("ctl.zavxoz_head", lang)]
        today = timezone.localdate()
        for name, due, amount, currency in rows:
            days = (due - today).days
            mark = "🔴" if days < 0 else ("🟡" if days <= 14 else "•")
            lines.append(f"{mark} {name}: {due:%d.%m.%Y} · {_fmt(amount, currency)}")
        if not rows:
            lines.append("—")
        out.append(Reply("\n".join(lines)))
    from .supply import inventory_text

    inventory = inventory_text(lang)
    if inventory:
        out.append(Reply(inventory))
    requests = open_requests(user, lang)
    out.extend(requests or [Reply(t("zr.none", lang))])
    out.append(Reply(t("zr.hint", lang)))
    return out


def jobs_view(user, lang="uz"):
    from apps.worker.models import JobStatus, WorkerJob
    from apps.worker.services import is_online

    qs = WorkerJob.objects.select_related("document").order_by("-created_at")
    if not _boss(user):
        qs = qs.filter(requested_by=user)
    queued = qs.filter(status=JobStatus.QUEUED).count()
    running = qs.filter(status=JobStatus.RUNNING).count()
    icons = {JobStatus.QUEUED: "⏳", JobStatus.RUNNING: "⚙️", JobStatus.DONE: "✅", JobStatus.ERROR: "❌"}
    lines = [t("ctl.jobs_head", lang, online="🟢" if is_online() else "🔴", queued=queued, running=running)]
    for job in qs[:10]:
        lines.append(f"{icons.get(job.status, '•')} {job.get_kind_display()} · {job.document.name[:50]}"
                     + (f" — {job.error[:80]}" if job.status == JobStatus.ERROR and job.error else ""))
    return [Reply("\n".join(lines))]


# ---------------------------------------------------------------- KPI e'loni

def _prev_month_end(day=None):
    day = day or timezone.localdate()
    return day.replace(day=1) - timedelta(days=1)


def kpi_month_text(month_end, rows, lang="uz"):
    from apps.pult.dispatcher import leaderboard_text

    return t("ctl.kpi_month", lang, month=month_end.strftime("%m.%Y")) + "\n\n" + (leaderboard_text(rows) or "—")


def kpi_approval(user, lang="uz", month_end=None):
    """Rahbar: o'tgan oy reytingi + «Tasdiqlash va e'lon qilish» tugmasi."""
    from apps.pult.dispatcher import leaderboard

    from .models import KpiPublication

    month_end = month_end or _prev_month_end()
    rows = leaderboard(month_end)
    text = kpi_month_text(month_end, rows, lang)
    published = KpiPublication.objects.filter(month=month_end.replace(day=1)).first()
    if published:
        return Reply(text + "\n\n" + t("ctl.kpi_published", lang, date=timezone.localtime(published.approved_at)
                                       .strftime("%d.%m.%Y")), html=True)
    if not rows or not can_confirm(user):
        return Reply(text, html=True)
    return Reply(text, [[(t("ctl.kpi_publish", lang), f"kp:ok:{month_end:%Y-%m}")]], html=True)


def ask_kpi_approval(day=None):
    """Celery (har oyning 1-kuni): rahbarlarga o'tgan oy reytingini tasdiqlashga yuboradi."""
    from apps.accounts.models import User
    from apps.telegram_bot.services import chat_language, send_message

    month_end = _prev_month_end(day)
    sent = 0
    for boss in User.objects.filter(is_active=True).exclude(telegram_chat_id__isnull=True).exclude(telegram_chat_id=""):
        if not can_confirm(boss):
            continue
        reply = kpi_approval(boss, chat_language(boss.telegram_chat_id), month_end)
        if reply.buttons:
            sent += bool(send_message(boss.telegram_chat_id, reply.text, parse_mode="HTML", buttons=reply.buttons))
    return sent


def publish_kpi(user, data, lang="uz"):
    """kp:ok:YYYY-MM — rahbar tasdiqladi: reyting hammaga (ТЗ: «рейтинг открыт всем»)."""
    from apps.accounts.models import User
    from apps.pult.dispatcher import leaderboard
    from apps.telegram_bot.services import chat_language, send_message

    from .models import KpiPublication

    if not can_confirm(user):
        return Reply(t("ctl.boss_only", lang))
    try:
        year, month = (int(x) for x in data.split(":")[2].split("-"))
        month_start = date(year, month, 1)
    except (IndexError, ValueError):
        return Reply(t("pd.expired", lang))
    month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if month_end >= timezone.localdate():
        return Reply(t("pd.expired", lang))
    rows = leaderboard(month_end)
    try:
        with transaction.atomic():
            publication = KpiPublication.objects.create(month=month_start, table=rows, approved_by=user)
    except IntegrityError:
        return Reply(t("pd.expired", lang))
    sent = 0
    for person in User.objects.filter(is_active=True).exclude(telegram_chat_id__isnull=True).exclude(telegram_chat_id=""):
        plang = chat_language(person.telegram_chat_id)
        sent += bool(send_message(person.telegram_chat_id, kpi_month_text(month_end, rows, plang), parse_mode="HTML"))
    publication.sent = sent
    publication.save(update_fields=["sent"])
    journal.record(user, "kpi", "publish", f"📈 KPI {month_end:%m.%Y}: {len(rows)} чел., отправлено {sent}",
                   {"kind": "kpi", "publication": publication.pk})
    return Reply(t("ctl.kpi_done", lang, sent=sent))


# ---------------------------------------------------------------- tugmalar

def handle_callback(user, data, lang="uz"):
    """ct:<ekran> — inline tugmalardan ekranlarni ochish."""
    screen = (data or "").split(":", 1)[-1]
    if user is None:
        return [Reply(t("not_linked", lang))]
    if screen == "journal":
        text, buttons = journal.journal_view(user, lang)
        return [Reply(text, buttons, html=True)]
    if screen == "kpi":
        return [kpi_approval(user, lang)] if _boss(user) else [Reply(t("ctl.boss_only", lang))]
    views = {"review": review_view, "load": load_view, "tasks": my_tasks, "finance": finance_view,
             "zavxoz": zavxoz_view, "jobs": jobs_view}
    view = views.get(screen)
    return view(user, lang) if view else [Reply(t("pd.expired", lang))]
