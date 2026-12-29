"""Dispetcher zadach: Pult vazifalarini Telegram tugmalari orqali boshqarish.

Bu modul faqat Django funksiyalaridan iborat (bot jarayoni ularni
``sync_to_async`` bilan chaqiradi), shuning uchun to'liq test qilinadi.
Barcha holat o'tishlari Pult'ning o'z ``run_action`` / ``send_report``
funksiyalari orqali — rol va holat tekshiruvi saytdagi bilan bir xil.

Callback formati (Telegram 64 bayt chegarasi): ``pd:<amal>:<№>[:<qiymat>]``
  a — qabul qilish (muddat bor)        o — o'z muddatini taklif qilish (kun)
  d — rad etish (sabab so'raladi)      p — kunlik foiz
  s — tekshiruvga topshirish           m — oraliq faylni keyinroq
"""
from dataclasses import dataclass, field
from datetime import timedelta
import re
from html import escape

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.core.validators import AllowedExtensionsValidator
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from apps.telegram_bot.services import chat_language
from apps.telegram_bot.texts import t

from .models import PultSettings, TaskWorkflow
from .models import WorkflowStatus as WS
from .services import (
    ACTIVE, PultError, WorkCalendar, _approver_for, acts_as_assignee, effective_status, is_boss, log_status,
    kpi_config, plan_date, run_action, send_report, task_metrics, today,
)

PERCENTS = (10, 25, 30, 45, 50, 70, 100)
OWN_DAYS = (3, 5, 7, 10, 15)
MID_FILE_AT = 0.5
FILE_LIMIT = 20 * 1024 * 1024  # bot Telegram'dan 20 MB gacha yuklab oladi
ALARM_TITLE = "Пульт: тревога №{n}"


@dataclass
class Reply:
    text: str
    buttons: list = field(default_factory=list)
    # Bot keyingi matn/faylni kutishi kerak bo'lsa: {"a": "days"|"decline"|"mid", "n": №}.
    wait: dict | None = None


def _lang(user):
    return chat_language(user.telegram_chat_id) if user and user.telegram_chat_id else "uz"


def user_by_chat(chat_id):
    return User.objects.filter(telegram_chat_id=str(chat_id), is_active=True).first()


# ---------------------------------------------------------------- tugmalar

def offer_buttons(wf, user):
    """Yangi vazifa: qabul / muddat taklifi / rad etish."""
    lang, n = _lang(user), wf.number
    if wf.task.deadline:
        first = [(t("pd.accept", lang), f"pd:a:{n}")]
    elif wf.days:
        first = [(t("pd.accept_days", lang, days=wf.days), f"pd:a:{n}")]
    else:
        first = [(t("pd.own_days", lang, days=d), f"pd:o:{n}:{d}") for d in OWN_DAYS]
    rows = [first]
    if not wf.days and not wf.task.deadline:
        rows.append([(t("pd.custom_days", lang), f"pd:k:{n}")])
    return rows + [[(t("pd.offer_terms", lang), f"pd:q:{n}")], [(t("pd.decline", lang), f"pd:d:{n}")]]


def assignment_reply(wf, user, lang, morning=False):
    task = wf.task
    status = effective_status(task, wf)
    due = plan_date(task, wf)
    title = t("pd.morning" if morning else "pd.assignment", lang)
    lines = [f"{title} №{wf.number}", task.project.name, task.title]
    if not morning:
        detail = wf.tz or task.description
        if detail:
            lines.append(detail[:1400])
        if wf.amount:
            lines.append(f"{wf.amount:,.0f} UZS".replace(",", " "))
    if due:
        lines.append(t("pd.due", lang, date=due.strftime("%d.%m.%Y")))
    elif wf.days:
        lines.append(t("pd.duration", lang, days=wf.days))
    else:
        lines.append(t("pd.ask_days", lang, n=wf.number))
    if status == WS.NEW:
        buttons = offer_buttons(wf, user)
    else:
        lines.append(f"{status} · {wf.done:.0%}")
        buttons = percent_buttons(wf, user)
        if not due and not wf.days:
            buttons.insert(0, [(t("pd.custom_days", lang), f"pd:k:{wf.number}")])
    return Reply("\n".join(lines), buttons)


def review_buttons(wf, user):
    lang = _lang(user)
    if wf.status == WS.APPROVAL:
        from .approvals import buttons, decision_makers
        if user and decision_makers(wf.task).filter(pk=user.pk).exists():
            return buttons(wf, lang)
        return []
    from apps.accounts.models import can_confirm
    if not can_confirm(user) or wf.task.assignee_id == user.pk:
        return []
    if wf.status == WS.DAYS_PROPOSED:
        return [[(t("pd.confirm_terms", lang), f"pd:c:{wf.number}")]]
    if wf.status == WS.REVIEW:
        row = [(t("pd.accept_work", lang), f"pd:v:{wf.number}")]
        if user is not None and is_boss(user):  # ТЗ: доработку отмечает только руководитель
            row.append((t("pd.rework", lang), f"pd:r:{wf.number}"))
        return [row]
    return None


def percent_buttons(wf, user=None):
    n = wf.number
    return [[(f"{p}%", f"pd:p:{n}:{p}") for p in PERCENTS[:4]], [(f"{p}%", f"pd:p:{n}:{p}") for p in PERCENTS[4:]]]


# ---------------------------------------------------------------- kiruvchi (bot)

def _wf(number):
    return TaskWorkflow.objects.select_related("task", "task__project").filter(number=number).first()


def _status_reply(lang, wf):
    wf.refresh_from_db()
    return Reply(t("pd.done", lang, n=wf.number, status=wf.status))


def _deadline_reply(user, lang, number, days=None):
    if days is None:
        task, wf = run_action(user, number, "accept", {"expect_status": WS.NEW})
    else:
        task, wf = run_action(user, number, "set_days", {"days": days})
    due = t("pd.due", lang, date=task.deadline.strftime("%d.%m.%Y"))
    return Reply(t("pd.done", lang, n=number, status=wf.status) + "\n" + due, percent_buttons(wf))


def handle_callback(chat_id, data):
    """Tugma bosilganda: holatni o'zgartiradi va javob matnini qaytaradi."""
    user = user_by_chat(chat_id)
    lang = chat_language(chat_id)
    if user is None:
        return Reply(t("pd.not_linked", lang))
    parts = data.split(":")
    if len(parts) < 3 or not re.fullmatch("[0-9]{1,10}", parts[2]):
        return Reply(t("pd.expired", lang))
    action, number = parts[1], int(parts[2])
    value = parts[3] if len(parts) > 3 else ""
    try:
        if action in ("yes", "no"):
            if (parts[0] != "pd" or len(parts) != 4 or not re.fullmatch("[a-f0-9]{32}", value)
                    or not str(chat_id).isdecimal()):
                return Reply(t("pd.expired", lang))
            approved = action == "yes"
            decision = "appr_ok" if approved else "appr_remarks"
            params = {} if approved else {"why": "Не согласовано в Telegram"}
            _, wf = run_action(user, number, decision, params, telegram_approval=value)
            label = t("pd.agreed" if approved else "pd.not_agreed", lang)
            return Reply(f"{label} · №{number} → {wf.stage if approved else wf.status}")
        if action == "a":
            return _deadline_reply(user, lang, number)
        if action == "o" and re.fullmatch(r"[1-9][0-9]{0,3}", value):
            return _deadline_reply(user, lang, number, int(value))
        if action == "k":
            wf = _wf(number)
            if (not wf or wf.task.assignee_id != user.pk or wf.days or wf.task.deadline
                    or effective_status(wf.task, wf) not in (WS.NEW, *ACTIVE)):
                return Reply(t("pd.expired", lang))
            return Reply(t("pd.enter_days", lang, n=number), wait={"a": "days", "n": number})
        if action in ("v", "c"):
            action_name, expected = ("review_ok", WS.REVIEW) if action == "v" else ("approve_days", WS.DAYS_PROPOSED)
            _task, wf = run_action(user, number, action_name, {"expect_status": expected})
            return _status_reply(lang, wf)
        if (action == "t" and len(parts) == 5 and re.fullmatch(r"[1-9][0-9]{0,3}", value)
                and re.fullmatch(r"[0-9]{1,12}", parts[4])):
            _task, wf = run_action(user, number, "accept_own", {"expect_status": WS.NEW, "days": int(value),
                                                                "amount": int(parts[4])})
            return _status_reply(lang, wf)
        if action in ("q", "d"):
            wf = _wf(number)
            if wf is None or effective_status(wf.task, wf) != WS.NEW or not acts_as_assignee(user, wf.task):
                return Reply(t("pd.expired", lang))
            if action == "q":
                return Reply(t("pd.enter_terms", lang, n=number), wait={"a": "terms", "n": number})
            return Reply(t("pd.ask_decline", lang, n=number), wait={"a": "decline", "n": number})
        if action == "r":
            wf = _wf(number)
            from apps.accounts.models import can_confirm
            if wf is None or effective_status(wf.task, wf) != WS.REVIEW or not can_confirm(user):
                return Reply(t("pd.expired", lang))
            return Reply(t("pd.ask_rework", lang, n=number), wait={"a": "rework", "n": number})
        if action == "p" and value.isdigit():
            return _report(user, lang, number, int(value))
        if action == "s":
            _task, wf = run_action(user, number, "submit", {})
            return Reply(t("pd.done", lang, n=number, status=wf.status))
        if action == "f":
            wf = _wf(number)
            if (wf is None or wf.task.assignee_id != user.pk or wf.mid_file_ok
                    or effective_status(wf.task, wf) not in ACTIVE):
                return Reply(t("pd.expired", lang))
            return Reply(t("pd.send_source", lang, n=number), wait={"a": "mid", "n": number})
        if action == "m":
            return Reply(t("pd.mid_later", lang))
    except PultError as exc:
        return Reply(f"⚠️ {exc.message}")
    return Reply(t("pd.expired", lang))


def _report(user, lang, number, pct):
    wf = _wf(number)
    if wf is None:
        return Reply(t("pd.expired", lang))
    before = wf.done
    send_report(user, [{"id": number, "done": pct}], "Telegram")
    reply = Reply(t("pd.report_saved", lang, n=number, pct=pct))
    if pct >= 100:
        reply.buttons = [[(t("pd.submit", lang), f"pd:s:{number}")]]
    elif pct / 100 >= MID_FILE_AT and not wf.mid_file_ok and (before < MID_FILE_AT or pct == 50):
        reply.text += "\n\n" + t("pd.ask_mid_file", lang, n=number)
        reply.buttons = [[(t("pd.later", lang), f"pd:m:{number}")]]
        reply.wait = {"a": "mid", "n": number}
    return reply


DAY_ANSWER = re.compile(r"\s*(?:[№#]\s*([0-9]{1,10})[\s:,-]+)?([1-9][0-9]{0,3})"
                        r"\s*(?:kun(?:da)?|кун(?:да)?|день|дня|дней|дн|days?)?[.!]?\s*", re.I)


def day_answer(chat_id, text, number=None, *, prompt=False):
    """Bind a reply to its message, or to the only recent unanswered offer."""
    match = DAY_ANSWER.fullmatch(text)
    if not match:
        if prompt:
            return Reply(t("pd.enter_days", chat_language(chat_id), n=number), wait={"a": "days", "n": number})
        return None
    user = user_by_chat(chat_id)
    lang = chat_language(chat_id)
    if not user:
        return Reply(t("pd.not_linked", lang)) if number else None
    if match[1]:
        if number and number != int(match[1]):
            return Reply(t("pd.pick_task", lang))
        number = int(match[1])
    if number is None:
        candidates = list(TaskWorkflow.objects.filter(
            Q(days__isnull=True) | Q(days=0),
            task__assignee=user, task__deadline=None, status__in=(WS.NEW, *ACTIVE),
            telegram_prompted_at__gte=timezone.now() - timedelta(hours=24),
        ).values_list("number", flat=True)[:2])
        if not candidates:
            return None
        if len(candidates) != 1:
            return Reply(t("pd.pick_task", lang))
        number = candidates[0]
    try:
        return _deadline_reply(user, lang, number, int(match[2]))
    except PultError as exc:
        return Reply(f"⚠️ {exc.message}")


def handle_text(chat_id, wait, text):
    """Kutilgan matn (rad etish sababi) keldi."""
    user = user_by_chat(chat_id)
    lang = chat_language(chat_id)
    if user is None:
        return Reply(t("pd.not_linked", lang))
    if wait.get("a") == "days":
        return day_answer(chat_id, text, wait["n"], prompt=True)
    if wait.get("a") == "terms":
        number = wait["n"]
        match = re.fullmatch(r"\s*([1-9][0-9]{0,3})\s*[,;/]\s*([0-9][0-9 ]*)\s*", text)
        if not match or len(match[2].replace(" ", "")) > 12:
            return Reply(t("pd.enter_terms", lang, n=number), wait=wait)
        days, amount = int(match[1]), int(match[2].replace(" ", ""))
        return Reply(t("pd.preview_terms", lang, n=number, days=days, amount=f"{amount:,}".replace(",", " ")),
                     [[(t("ag.confirm", lang), f"pd:t:{number}:{days}:{amount}")]])
    if wait.get("a") not in ("decline", "rework") or not text.strip():
        return Reply(t("pd.expired", lang))
    action, expected = ("decline", WS.NEW) if wait["a"] == "decline" else ("review_back", WS.REVIEW)
    try:
        _task, wf = run_action(user, wait["n"], action, {"why": text.strip()[:1000], "expect_status": expected})
    except PultError as exc:
        return Reply(f"⚠️ {exc.message}")
    return Reply(t("pd.done", lang, n=wf.number, status=wf.status))


def handle_file(chat_id, wait, filename, data, mime_type=""):
    """Kutilgan oraliq fayl keldi: vazifa bo'limiga hujjat (reviziya) bo'lib
    tushadi — Arxivarius uni Drive'ga joylaydi."""
    from apps.documents.archivist import add_revision, find_same_file
    from apps.documents.models import AuditLog, Document, DocumentVersion
    from apps.documents.naming import standardize

    user = user_by_chat(chat_id)
    lang = chat_language(chat_id)
    if user is None:
        return Reply(t("pd.not_linked", lang))
    wf = _wf(wait.get("n"))
    if (wf is None or wait.get("a") != "mid" or wf.mid_file_ok or effective_status(wf.task, wf) not in ACTIVE
            or not acts_as_assignee(user, wf.task)):
        return Reply(t("pd.expired", lang))
    try:
        AllowedExtensionsValidator()(ContentFile(b"", name=filename))
    except ValidationError:
        return Reply(t("pd.file_bad", lang))
    if len(data) > FILE_LIMIT:
        return Reply(t("pd.file_bad", lang))

    task = wf.task
    upload = ContentFile(bytes(data), name=filename)
    same = find_same_file(task.project, task.section, filename)
    with transaction.atomic():
        upload = standardize(upload, task.section, same)
        if same is not None:
            add_revision(same, upload, user, notes=f"№{wf.number}: промежуточный файл")
            document = same
        else:
            document = Document.objects.create(
                name=f"№{wf.number} {task.title} — промежуточный"[:255], doc_type="intermediate",
                project=task.project, section=task.section, uploaded_by=user,
                file=upload, file_size=len(data), mime_type=mime_type or "", source_name=filename[:255],
            )
            DocumentVersion.objects.create(
                document=document, version_number=document.version,
                file=document.file.name, file_size=document.file_size, uploaded_by=user,
                notes=f"№{wf.number}: промежуточный файл",
            )
    AuditLog.log(obj=document, action="uploaded", user=user, details={"source": "telegram", "pult": wf.number})
    wf.mid_file_ok = True
    wf.save(update_fields=["mid_file_ok", "updated_at"])
    log_status(task, wf, user, f"Промежуточный файл: {filename}")
    approver = _approver_for(task)
    if approver is not None and approver.id != user.id:
        notify_user(approver, "task", f"№{wf.number}: промежуточный файл",
                    f"«{task.title}»: {filename}", link=f"/documents/{document.pk}/")
    return Reply(t("pd.mid_saved", lang, n=wf.number, name=filename))


# ---------------------------------------------------------------- chiquvchi (Celery)

def _send(user, text, buttons):
    from apps.telegram_bot.services import send_message

    return send_message(user.telegram_chat_id, text, parse_mode=None, buttons=buttons)


def deliver_assignment(workflow_id, user_id, morning=None):
    """Read current data at delivery time, including reassignment and channel preferences."""
    qs = TaskWorkflow.objects.filter(pk=workflow_id, task__assignee_id=user_id,
                                     task__assignee__is_active=True)
    wf = qs.select_related("task__assignee__notification_preference", "task__project").first()
    if not wf or effective_status(wf.task, wf) not in (WS.NEW, *ACTIVE):
        return None
    user = wf.task.assignee
    prefs = getattr(user, "notification_preference", None)
    channel = "deadline" if morning else "task"
    if not user.telegram_chat_id or (prefs and not prefs.allows_channel(channel, "telegram")):
        return None
    if morning and (morning != today().isoformat() or wf.telegram_reminded_on == today()):
        return None
    if not morning and wf.telegram_prompted_at:
        return None
    reply = assignment_reply(wf, user, _lang(user), morning=bool(morning))
    if morning and not qs.exclude(telegram_reminded_on=today()).update(telegram_reminded_on=today()):
        return None
    sent = False
    try:
        sent = _send(user, reply.text, reply.buttons)
    finally:
        if morning and not sent:
            qs.filter(telegram_reminded_on=today()).update(telegram_reminded_on=None)
    if sent:
        qs.update(telegram_prompted_at=timezone.now())
    return bool(sent)


def ask_daily_reports(user, workflows):
    """Kunlik hisobot so'rovi: har vazifaga alohida xabar, foiz tugmalari bilan."""
    lang = _lang(user)
    for wf in workflows:
        _send(user, t("pd.report_ask", lang, n=wf.number, title=wf.task.title, pct=round(wf.done * 100)),
              percent_buttons(wf, user))


def alarm_level(task, wf, settings):
    """Trevoga darajasi: 70 — muddatning 70% o'tdi, ish 70% emas;
    50 — yarmi o'tdi, ish 50% emas; None — hammasi joyida."""
    metrics = task_metrics(task, wf, effective_status(task, wf), settings)
    elapsed = metrics["elapsed"]
    if elapsed is None:
        return None, metrics
    if elapsed >= 0.7 and wf.done < 0.7:
        return 70, metrics
    if elapsed >= 0.5 and wf.done < 0.5:
        return 50, metrics
    return None, metrics


def _alarm_notice(user, title, text, buttons, task, since):
    if Notification.objects.filter(user=user, title=title, created_at__gte=since).exists():
        return 0
    if user.telegram_chat_id and not _send(user, text, buttons):
        return 0
    notify_user(user, "deadline", title, text, link=f"/tasks/{task.pk}/", send_telegram=False)
    return 1


def send_alarms():
    """Request the source at half term and escalate overdue progress to the designated director."""
    day = today()
    if not WorkCalendar().is_work(day):
        return 0
    settings = PultSettings.load()
    since = timezone.now() - timedelta(hours=20)
    from apps.ai_agents.supervision import report_recipients
    recipients = list(report_recipients())
    sent = 0
    for wf in (TaskWorkflow.objects.filter(status__in=ACTIVE, start_date__isnull=False, task__assignee__isnull=False)
               .select_related("task", "task__assignee", "task__project")):
        task, user = wf.task, wf.task.assignee
        if effective_status(task, wf) not in ACTIVE or not user.is_active:
            continue
        level, metrics = alarm_level(task, wf, settings)
        elapsed = metrics["elapsed"]
        if elapsed is None or elapsed < MID_FILE_AT:
            continue
        lang = _lang(user)
        plan = plan_date(task, wf)
        fields = dict(n=wf.number, title=task.title, elapsed=round(elapsed * 100), pct=round(wf.done * 100),
                      plan=plan.strftime("%d.%m.%Y") if plan else "—")
        if level == 70:
            for recipient in recipients:
                if recipient.pk != user.pk:
                    sent += _alarm_notice(recipient, f"Пульт: 70% №{wf.number}",
                                          t("pd.alarm_70", _lang(recipient), **fields), [], task, since)
        if level or not wf.mid_file_ok:
            buttons = percent_buttons(wf, user) if level else []
            messages = [t(f"pd.alarm_{level}", lang, **fields)] if level else []
            if not wf.mid_file_ok:
                messages.append(t("pd.source_due", lang, **fields))
                buttons.append([(t("pd.attach", lang), f"pd:f:{wf.number}")])
            sent += _alarm_notice(user, ALARM_TITLE.format(n=wf.number), "\n".join(messages), buttons, task, since)
    return sent


# ---------------------------------------------------------------- KPI

def kpi_rules(lang="uz"):
    s = PultSettings.load()

    def fmt(x):
        return f"{x:+g}"

    return t("pd.kpi_rules", lang, early=fmt(s.points_early), ontime=fmt(s.points_ontime),
             late=fmt(s.points_late_big), late_days=s.late_days, clean=fmt(s.points_clean),
             rework=f"{s.points_per_rework:g}", missed=f"{s.points_per_missed:g}", missed_max=f"{s.missed_max:g}")


def kpi_table(day=None):
    """Oy bo'yicha reyting: [(user_id, ball, vazifalar soni)], ko'pdan kamga.
    Ball — oy ichida qabul qilingan vazifalar uchun Pult KPI formulasi."""
    day = day or today()
    start = day.replace(day=1)
    settings = PultSettings.load()
    totals = {}
    for wf in (TaskWorkflow.objects.filter(status=WS.ACCEPTED, finished_at__gte=start, finished_at__lte=day,
                                           task__assignee__isnull=False).select_related("task")):
        points = task_metrics(wf.task, wf, WS.ACCEPTED, settings)["points"]
        if points is None:
            continue
        pts, n = totals.get(wf.task.assignee_id, (0, 0))
        totals[wf.task.assignee_id] = (pts + points, n + 1)
    return sorted(((uid, p / n, n) for uid, (p, n) in totals.items()), key=lambda r: (-r[1], str(r[0])))


def leaderboard(day=None):
    """Oy reytingi (min_tasks dan ko'p vazifasi borlar): [{place, user, name, points, tasks, cat, bonus}]."""
    day = day or today()
    settings = PultSettings.load()
    ranked = [row for row in kpi_table(day) if row[2] >= settings.min_tasks]
    people = User.objects.in_bulk([uid for uid, _, _ in ranked])
    levels = sorted(kpi_config(settings)["levels"], key=lambda level: -level["min"])
    rows = []
    for uid, avg, n in ranked:
        level = next((level for level in levels if avg >= level["min"]), levels[-1])
        rows.append({"place": 1 + sum(peer > avg for _, peer, _ in ranked), "user": str(uid),
                     "name": people[uid].full_name[:60], "points": round(avg, 2), "tasks": n,
                     "cat": level["cat"], "bonus": level["bonus"]})
    return rows


def leaderboard_text(rows):
    return "\n".join(f"{r['place']}. {escape(r['name'], quote=False)} · {r['points']:.2f} · {r['cat']} (+{r['bonus']:.0%})"
                     for r in rows)


def kpi_summary(user, lang="uz", day=None):
    day = day or today()
    table = kpi_table(day)
    settings = PultSettings.load()
    ranked = [row for row in table if row[2] >= settings.min_tasks]
    points, tasks = next(((avg, n) for uid, avg, n in table if uid == user.pk), (0, 0))
    rank = 1 + sum(avg > points for _, avg, _ in ranked) if tasks >= settings.min_tasks and tasks else None
    head = t("pd.kpi", lang, month=day.strftime("%m.%Y"), points=f"{points:g}", tasks=tasks,
             rank=rank or "—", total=len(ranked) or "—")
    lines = [head, kpi_rules(lang)]
    board = leaderboard_text(leaderboard(day))
    if board:
        lines.append(board)
    return "\n\n".join(lines)


def active_for(user):
    """Ijrochining faol vazifalari (bot /report buyrug'i uchun)."""
    return [
        wf for wf in TaskWorkflow.objects.filter(status__in=ACTIVE).filter(Q(task__assignee=user))
        .select_related("task", "task__project")
        if effective_status(wf.task, wf) in ACTIVE
    ]

