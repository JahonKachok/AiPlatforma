"""Private Telegram entry point for the same coordinator cards as the website."""
import re
import uuid

from django.conf import settings
from django.db.models import OuterRef, Subquery
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import can_confirm
from apps.documents.models import DocumentVersion
from apps.documents.services import file_basename
from apps.pult.services import is_boss
from apps.worker.services import INPUT_EXT

from . import coordinator, journal, services, supervision
from .models import AgentAssignment
from .monitoring import AGENT_NAMES
from .orchestrator import Reply

PREFIX = re.compile(r"^(?:/coordinator(?:@\w+)?|koordinator|координатор)(?=$|[\s,:])[\s,:]*", re.I)
GUIDE = ("Har bir topshiriqni yangi qatordan yozing. Masalan\n"
         "/coordinator Xodimlar yuklamasi\nKPI\n\n"
         "Ixtiyoriy alohida qatorlar: Loyiha: nomi va Muddat: 31.12.2027 17:30.\n"
         "Ovozli xabarni «Koordinator» deb boshlang.")
DENIED = "Koordinator faqat Telegramga ulangan rahbar yoki admin uchun ochiq."
FILE_CODES = {"printer": "p", "gost": "g", "norm_control": "n", "translator": "t"}


def _url(name, *args):
    return settings.FRONTEND_URL.rstrip("/") + reverse(name, args=args)


def _chunks(text):
    while len(text) > 2000:
        end = text.rfind("\n", 0, 2000)
        if end <= 0:
            end = 2000
        yield Reply(text[:end])
        text = text[end:].lstrip("\n")
    if text:
        yield Reply(text)


def _card(item, note):
    label = AGENT_NAMES.get(item.agent, "Qaysi agent bajarsin?")
    text = f"#{item.pk} · {label} · {note}\n{item.brief[:350]}"
    if item.project_id:
        text += f"\nLoyiha · {item.project.name}"
    if item.due_at:
        label_due = "Muddat o‘tdi" if getattr(item, "overdue", False) else "Muddat"
        text += f"\n{label_due} · {timezone.localtime(item.due_at):%d.%m.%Y %H:%M}"
    if item.job_id:
        return Reply(text + "\n" + item.job.get_status_display())
    if not can_confirm(item.owner):
        return Reply(text)
    if item.finished_at or coordinator.busy(item):
        return Reply(text + ("\nYakunlangan" if item.finished_at else "\nJarayonda"))
    if not item.agent:
        options = [(str(name), f"co:set:{item.pk}:{key}") for key, name in AGENT_NAMES.items()]
        return Reply(text, [options[i:i+2] for i in range(0, len(options), 2)])
    if item.agent in coordinator.FILE_AGENTS:
        kinds = coordinator.file_kinds(item.agent, item.brief)
        extensions = [ext[1:] for kind in kinds for ext in INPUT_EXT[kind]]
        latest = DocumentVersion.objects.filter(document=OuterRef("pk")).order_by("-revision")
        docs = coordinator.documents(item.owner, item.project_id).annotate(latest=Subquery(latest.values("pk")[:1])).filter(
            latest__isnull=False, file__iregex=r"\.(" + "|".join(extensions) + ")$"
        ).order_by("-updated_at", "-pk")[:5]
        buttons = [[(f"{doc.project.name[:18]} · {file_basename(doc)[:40]}",
                     f"co:{FILE_CODES[item.agent]}:{item.pk}:{doc.latest.hex}")] for doc in docs]
        hint = "Ishga yuborish uchun faylni tanlang" if buttons else "Mos fayl topilmadi. Saytda fayl yuklang."
        return Reply(f"{text}\n{hint}\n" + _url("ai_agents:coordinator") + f"?card={item.pk}#task-{item.pk}", buttons)
    if item.agent == "archivist":
        return Reply(text + "\nQidiruv matnini kiriting\n" +
                     _url("ai_agents:coordinator") + f"?card={item.pk}#task-{item.pk}")
    return Reply(text + "\n" + coordinator.ACTIONS[item.agent],
                 [[("Boshlash", f"co:run:{item.pk}:{item.agent}")]])


def handle(user, text, chat_id, message_id):
    text = text.strip()
    explicit = PREFIX.match(text)
    if not explicit and not re.search(r"[\n;\\]|\s(?:va|hamda|и|and)\s", text, re.I):
        return None
    if not user or not is_boss(user) or not str(chat_id).isdecimal() or user.telegram_chat_id != str(chat_id):
        return [Reply(DENIED)] if explicit else None
    if explicit:
        text = text[explicit.end():].strip()
    if not text:
        cards = supervision.tracked(AgentAssignment.objects.filter(owner=user), timezone.now())
        cards = cards.exclude(state__in=("done", "error")).select_related("job", "project").order_by("assigned_at")
        intro = GUIDE if can_confirm(user) else "Ko‘rish rejimi. Topshiriqlarni faqat administrator boshqaradi."
        return [Reply(intro)] + [_card(c, supervision.STATES[c.state]) for c in cards[:10]]
    if not can_confirm(user):
        return [Reply("Koordinatorga topshiriq berish faqat administrator uchun ochiq.")] if explicit else None
    try:
        text, project, due_at = coordinator.parse_brief(user, text)
        items = coordinator.plan(text)
    except ValueError as exc:
        return [Reply(str(exc))] if explicit else None
    if not explicit and sum(bool(key) for _, key in items) < 2:
        return None
    batch = uuid.uuid5(uuid.NAMESPACE_URL, f"gastec:telegram:{chat_id}:{message_id}")
    if coordinator.preview_only(text, items):
        parts = []
        for row in coordinator.run_batch(user, batch, items, project=project, due_at=due_at):
            name = AGENT_NAMES.get(row["key"], "Koordinator")
            parts.append(f"{name} · {row['state']}\n{row['body']}")
            for doc in row.get("documents", []):
                url = _url("documents:download" if doc["download"] else "documents:detail", doc["pk"])
                parts.append(f"{doc['date']:%d.%m.%Y} · {doc['name']}\n{url}")
        return list(_chunks("\n\n".join(parts)))
    try:
        cards = coordinator.assign(user, batch, items, project=project, due_at=due_at)
    except ValueError as exc:
        return [Reply(str(exc))]
    seen = set()
    replies = []
    for item, created in cards:
        if item.pk not in seen:
            replies.append(_card(item, "Biriktirildi" if created and item.agent else
                                 "Aniqlashtiring" if created else "Mavjud kartochka"))
            seen.add(item.pk)
    return replies


def callback(user, data, chat_id):
    if not can_confirm(user) or user.telegram_chat_id != str(chat_id) or not str(chat_id).isdecimal():
        return [Reply(DENIED)]
    stale = [Reply("Kartochka o‘zgardi. /coordinator orqali yangilang.")]
    file_match = re.fullmatch(r"co:([pgnt]):([0-9]{1,18}):([a-f0-9]{32})(?::(ru|en|zh))?", data)
    if file_match:
        code, pk, version, lang = file_match.groups()
        item = AgentAssignment.objects.filter(owner=user, pk=pk, finished_at=None).first()
        if not item or FILE_CODES.get(item.agent) != code:
            return stale
        doc = coordinator.documents(user, item.project_id).filter(versions__pk=version).first()
        if not doc:
            return stale
        if code == "t" and not lang:
            return [Reply("Tarjima tilini tanlang", [[(name, f"{data}:{key}") for key, name in
                          (("ru", "Ruscha"), ("en", "Inglizcha"), ("zh", "Xitoycha"))]])]
        try:
            coordinator.execute(item, {"document": doc.pk, "version": version, "language": lang})
        except ValueError as exc:
            return [Reply(str(exc))]
        return [Reply(f"#{pk} · Navbatda · {file_basename(doc)}")]
    match = re.fullmatch(r"co:(run|set):([0-9]{1,18}):([a-z_]+)", data)
    if not match or match[3] not in AGENT_NAMES:
        return stale
    action, pk, key = match.groups()
    qs = AgentAssignment.objects.filter(owner=user, pk=pk, finished_at=None)
    if action == "set":
        if not qs.filter(agent="", started_at=None).update(agent=key, assigned_at=timezone.now(), reminded_at=None):
            return stale
        item = qs.get()
        journal.record(user, key, "reassigned", f"#{pk} · {item.brief}")
        return [_card(item, "Biriktirildi")]
    item = qs.filter(agent=key).first()
    if not item or key in coordinator.FILE_AGENTS or key == "archivist":
        return stale
    if key == "secretary" and services.rate_limited(user):
        return [Reply("AI so‘rovlari chegarasiga yetdingiz.")]
    try:
        coordinator.execute(item, {})
    except ValueError as exc:
        return [Reply(str(exc))]
    item.refresh_from_db()
    return list(_chunks(f"#{pk} · {AGENT_NAMES[key]}\n{item.result}"))
