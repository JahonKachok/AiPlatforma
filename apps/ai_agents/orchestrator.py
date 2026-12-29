"""Orchestrator (AI Router): Telegram xabarini kerakli agentga yo'naltiradi.

Token tejash tartibi:
1. Kalit so'zlar (0 token): pul + summa -> Kaznachey/Zavxoz, «zip / tashlab ber»
   -> Arxivarius, «kpi / reyting» -> KPI, «eslab qol» -> xotira.
2. Mos agent bo'lsa — bitta qisqa LLM chaqiruvi, qat'iy JSON (prompts.py).
3. Bajarishni Python qiladi; pul yozuvlari foydalanuvchi tasdig'idan keyin.
4. Hech biriga tushmagan xabar — None: bot oddiy AI chat'ga (answer_telegram) beradi.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.telegram_bot.texts import t

from . import learning, prompts
from .models import AgentMemory, PendingAction
from .printing import printer_kinds, word_pdf
from .services import ask_json, format_chat_history

PENDING_TTL = timedelta(hours=24)
MEMORY_LIMIT = learning.MEMORY_LIMIT

_AMOUNT = re.compile(r"\d|\b(?:ming|million|milliard|yuz|тысяч\w*|миллион\w*|миллиард\w*|"
                     r"bir|ikki|uch|to[‘’'ʻ]?rt|besh|olti|yetti|sakkiz|to[‘’'ʻ]?qqiz|o[‘’'ʻ]?n|"
                     r"yigirma|o[‘’'ʻ]?ttiz|qirq|ellik|oltmish|yetmish|sakson|to[‘’'ʻ]?qson|"
                     r"один|одну|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|"
                     r"\w+надцать|\w+дцать|\w+десят|сорок|сто|двести|триста|\w+сот)\b", re.I)
_MONEY = re.compile(
    r"(\$|доллар|dollar|so['ʻ’]?m\b|сум|сўм|usd|uzs|o['ʻ’]?tkaz|to['ʻ’]?la|berdim|oldim|tushdi|kirim|chiqim|"
    r"xarajat|перев[её]л|перечисл|оплат|заплат|получил|поступ|расход|приход|ijara|аренд|zarplata|maosh|зарплат|"
    r"kanselyar|канцел|mebel|мебел|remont|ta['ʻ’]?mir|ремонт|inventar|инвентар|kommunal|коммунал|soliq|налог|"
    r"купил|закупил|sotib oldim|xarid)",
    re.I,
)
_OFFICE = re.compile(
    r"(ofis|офис|ijara|аренд|zarplata|maosh|oylik|зарплат|kanselyar|канцел|mebel|мебел|remont|ta['ʻ’]?mir|"
    r"ремонт|inventar|инвентар|kommunal|коммунал|soliq|налог|svet|elektr|internet)",
    re.I,
)
_ARCHIVE = re.compile(r"(\bzip\b|архив|arxiv|tashlab ber|скинь|отправь .*(раздел|чертеж|файл)|razdel)", re.I)
# «Agentlar qanday ishlaydi?» — qo'llanma (learning.overview), LLM'siz.
_GUIDE = re.compile(r"(\bagent\w*|агент\w*|qanday ishlaysan|nima(lar)? qila olasan|как ты работаешь|"
                    r"что ты умеешь|how do you work|what can you do)", re.I)
_KPI = re.compile(r"(\bkpi\b|reyting|рейтинг|ballarim|мои баллы|\bball\b)", re.I)
_MEMORY = re.compile(r"^\s*(eslab qol\w*|esla\w*|запомни\w*|remember)\s*[:,-]?\s*(?P<text>.+)$", re.I | re.S)
# Tuzatish qaysi agentga tegishli (bo'lmasa — hammasiga).
_MEMORY_AGENT = [
    ("translator", r"tarjim|перев|translat|matn|текст|шрифт|shrift"),
    ("printer", r"pdf|shtamp|штамп|печат|ramka|рамк"),
    ("norm_control", r"normo|нормо|tekshir|провер"),
    ("secretary", r"xat|письм|shartnom|договор|imzo|подпис|muhr|печать"),
    ("treasurer", r"pul|so['ʻ’]?m|dollar|оплат|kirim|chiqim"),
    ("quartermaster", r"ofis|ijara|zarplata|офис|аренд"),
]
_WORKER = [
    ("drawing_pipeline", re.compile(r"(chizmalar konveyeri|dwg konveyer|конвейер чертежей|конвейер dwg)", re.I)),
    ("gost", re.compile(r"(?:оформ\w*.*\bГОСТ|ГОСТ.*оформ|gost.*rasmiy|rasmiy.*gost|format.*gost)", re.I)),
    ("translator", re.compile(r"(tarjima qil|переведи|translate)", re.I)),
    ("printer", re.compile(r"(pdf ga|pdf qil|в pdf|to pdf|shtamp|штамп)", re.I)),
    ("norm_control", re.compile(r"(normokontrol|нормоконтрол|norm control)", re.I)),
    ("secretary", re.compile(r"((xat|shartnoma|tijorat taklifi|kp|кп)\w* tayyorla|(подготовь|составь|напиши) "
                             r"(письмо|договор|кп|коммерческое предложение)|draft an? (letter|contract|commercial offer|quote))",
                             re.I)),
]

OFFICE_STORE = {  # Zavxoz toifasi -> AdministrativeExpense.category
    "rent": "rent", "stationery": "supplies", "utilities": "utilities", "tax": "tax", "other": "other",
    "salary": "Зарплата", "furniture": "Мебель", "inventory": "Инвентарь", "repair": "Ремонт",
}


_SUPPLY_ITEMS = re.compile(
    r"(stul|стул|kreslo|кресл|\bstol\b|\bстол\b|qog['ʻ’]?oz|бумаг|картридж|kartrij|ruchka|ручк|kanselyar|канцел|"
    r"mebel|мебел|inventar|инвентар|принтер|monitor|монитор|noutbuk|ноутбук|kompyuter|компьютер|kuler|кулер|"
    r"\bsuv\b|вод[ауы]\b|shkaf|шкаф|lampa|ламп|kondits|кондиц|papka|папк|skotch|скотч|marker|маркер)", re.I)
_SUPPLY_ASK = re.compile(r"(kerak|нужн|купи|купить|sotib ol|olib ber|заявк|zayavka|закаж|закуп|buyurtma)", re.I)
# «Отчёт по Иванову», «Ivanov bo'yicha hisobot» — Kaznachey hisoboti (rahbar uchun).
_PERSON_REPORT = re.compile(r"((отч[её]т|сверк\w*)\s+(по|с)\s+\w|\w+\s+bo['ʻ’]?yicha\s+(hisobot|sverka)|report on\s+\w|"
                            r"сколько (мы )?(заплатил|выплатил|перевел|перевёл)|qancha (to['ʻ’]?la|ber|o['ʻ’]?tkaz))", re.I)


@dataclass
class Reply:
    text: str
    buttons: list = field(default_factory=list)
    html: bool = False
    agent: str = ""  # javob bergan agent — bot «✏️ O'rgatish» tugmasini qo'yadi
    # Bot keyingi matnni kutishi kerak bo'lsa: {"a": "zr_amount", "n": №} (dispatcher.Reply bilan bir xil).
    wait: dict | None = None
    followup: dict | None = None


# ---------------------------------------------------------------- yordamchilar

def _memory_rules(user, agent):
    return learning.memory_rules(user, agent)


def _projects(user, limit=40):
    from apps.projects.permissions import visible_projects_for

    return list(visible_projects_for(user).exclude(status="completed").order_by("-created_at")
                .values_list("name", flat=True)[:limit])


def _context(user, text, history=None):
    names = "; ".join(n[:40] for n in _projects(user))
    return (f"today={timezone.localdate().isoformat()}\nprojects: {names or '-'}\n"
            f"{format_chat_history(history)}message: {text[:1500]}")


def _find_project(user, name):
    from apps.projects.permissions import visible_projects_for

    name = (name or "").strip()
    if not name:
        return None
    qs = visible_projects_for(user)
    exact = list(qs.filter(name__iexact=name)[:2])
    if len(exact) == 1:
        return exact[0]
    found = list(qs.filter(name__icontains=name)[:2])
    return found[0] if len(found) == 1 else None


def _fmt(amount, currency):
    return f"{amount:,.2f}".rstrip("0").rstrip(".").replace(",", " ") + (" USD" if currency == "USD" else " so'm")


def _confirm_buttons(lang, pending):
    return [[(t("ag.confirm", lang), f"ag:ok:{pending.pk}"), (t("ag.cancel", lang), f"ag:no:{pending.pk}")]]


def _date(value):
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return timezone.localdate()


# ---------------------------------------------------------------- kirish nuqtasi

def route(text):
    """Kalit so'zlar bo'yicha agent (LLM'siz). None — oddiy chat."""
    if _MEMORY.match(text):
        return "memory"
    if _KPI.search(text):
        return "kpi"
    if _AMOUNT.search(text) and _MONEY.search(text):
        return "quartermaster" if _OFFICE.search(text) or _SUPPLY_ITEMS.search(text) else "treasurer"
    if _SUPPLY_ASK.search(text) and _SUPPLY_ITEMS.search(text):
        return "supply"
    if word_pdf(text):
        return "printer"
    for agent, rx in _WORKER:
        if rx.search(text):
            return agent
    if _ARCHIVE.search(text):
        return "archivist"
    if len(text) <= 120 and _GUIDE.search(text):
        return "guide"
    return None


def handle(user, text, lang="uz", *, history=None, followup=None):
    """Xabarni agent bajaradi -> Reply; agentga tegishli bo'lmasa None (chat)."""
    text = (text or "").strip()
    if followup:
        reply = _resume(user, text, lang, followup)
        if reply is not None:
            return reply
    agent = route(text)
    if agent is None:
        if len(text) <= 160 and _PERSON_REPORT.search(text):
            reply = person_report(user, lang, text)
            if reply is not None:
                reply.agent = "treasurer"
            return reply
        return None
    if agent == "supply":
        from .supply import request_from_text

        reply = request_from_text(user, text, lang, history=history)
        reply.agent = "quartermaster"
        return reply
    if agent == "memory":
        return _remember(user, lang, _MEMORY.match(text).group("text"))
    if agent == "guide":
        body, buttons = learning.overview(user, lang)
        return Reply(body, buttons, html=True)
    if agent == "kpi":
        from apps.pult.dispatcher import kpi_summary

        reply = Reply(kpi_summary(user, lang), html=True)
    elif agent in ("treasurer", "quartermaster"):
        reply = _finance(user, lang, text, agent, history)
    elif agent == "archivist":
        reply = _archive(user, lang, text, history=history)
    else:
        reply = _worker(user, lang, text, agent, history=history)
    if reply is not None:
        reply.agent = agent
    return reply


_TRANSLATION_LANGUAGES = {
    "zh": r"zh|xitoy(?:cha(?:ga)?| tili(?:ga|da))?|китайск(?:ий|ом)|chinese",
    "ru": r"ru|rus(?:cha(?:ga)?| tili(?:ga|da))?|русск(?:ий|ом)|russian",
    "en": r"en|ingliz(?:cha(?:ga)?| tili(?:ga|da))?|английск(?:ий|ом)|english",
}


def _resume(user, text, lang, followup):
    """Agent so'ragan qiymatni qabul qilib, boshlangan so'rovni davom ettiradi."""
    value = text.strip(" \t\n.!")
    if not value:
        return None
    field = followup["field"]
    if field == "choice":
        for label, callback in followup["choices"]:
            if label.casefold() == value.casefold():
                return confirm(user, callback, lang)
        return None
    if field == "project":
        from apps.projects.permissions import visible_projects_for

        matches = list(visible_projects_for(user).filter(name__iexact=value).values_list("name", flat=True)[:2])
        if len(matches) != 1:
            return None
        value = matches[0]
    elif field == "target_lang":
        value = next((code for code, names in _TRANSLATION_LANGUAGES.items()
                      if re.fullmatch(rf"(?:на |to |into )?(?:{names})", value, re.I)), None)
        if value is None:
            return None
    else:
        from apps.accounts.models import User

        if not User.objects.filter(is_active=True, full_name__iexact=value).exists():
            return None

    data = {**followup["data"], field: value}
    agent, request = followup["agent"], followup["request"]
    if agent == "archivist":
        reply = _archive(user, lang, request, data=data)
    else:
        reply = _worker(user, lang, request, agent, data=data)
    reply.agent = agent
    return reply


def _file_followup(field, data, agent, text):
    return {"field": field, "data": data, "agent": agent, "request": text[:1500]}


def _remember(user, lang, text):
    from . import journal

    agent = next((a for a, rx in _MEMORY_AGENT if re.search(rx, text, re.I)), "*")
    memory = AgentMemory.objects.create(user=user, agent=agent, text=text.strip()[:500])
    journal.record(user, "memory", "remember", f"🧠 {memory.text[:200]}", {"kind": "memory", "memory": memory.pk})
    return Reply(t("ag.remembered", lang))


# ---------------------------------------------------------------- Kaznachey / Zavxoz

def _finance(user, lang, text, agent, history):
    from apps.accounts.models import can_confirm

    if not can_confirm(user):
        if agent == "quartermaster":  # xodim — zayavka, rahbar tasdiqlaydi
            from .supply import request_from_text

            return request_from_text(user, text, lang, history=history)
        return Reply(t("ag.finance_denied", lang))
    data = ask_json(prompts.FINANCE + _memory_rules(user, agent), _context(user, text, history),
                    prompts.FINANCE_SCHEMA, agent=agent, max_tokens=600)
    if not data:
        return Reply(t("ag.not_understood", lang))
    if data["scope"] == "none" or not data["amount"] or data["amount"] <= 0:
        return None  # pul amali emas — oddiy chat javob bersin
    money = _fmt(float(data["amount"]), data["currency"])
    day = _date(data["date"])
    data["date"] = day.isoformat()
    if data["scope"] == "office":
        pending = PendingAction.objects.create(user=user, kind="office_expense", payload=data)
        summary = t("ag.office_summary", lang, money=money, cat=data["office_category"],
                    who=data["counterparty"] or "—", date=day.strftime("%d.%m.%Y"), note=data["note"] or "—")
        return Reply(summary, _confirm_buttons(lang, pending))
    pending = PendingAction.objects.create(user=user, kind="project_operation", payload=data)
    return _next_step(user, lang, pending)


# --- Kaznachey aniqlashtirishlari: loyiha -> odam («Люди») -> tasdiq.
# ТЗ: «ищет расхождения и спрашивает, а не выбирает молча».

MAX_CHOICES = 6


def _norm(value):
    return re.sub(r"[^\w ]+", " ", (value or "").lower().replace("ё", "е")).split()


def _close(a, b):
    """Ikki so'z bir odamni bildiradimi (kelishik qo'shimchalari: «Иванову» ~ «Иванов»)."""
    common = 0
    for x, y in zip(a, b):
        if x != y:
            break
        common += 1
    return common >= max(3, min(len(a), len(b)) - 2)


def match_people(name, people):
    """Ism bo'yicha nomzodlar: aniq mos kelsa — bitta, aks holda o'xshashlar."""
    query = _norm(name)
    if not query:
        return []
    exact = [p for p in people if _norm(p) == query]
    if exact:
        return exact[:1]
    words = [w for w in query if len(w) >= 3] or query
    return [p for p in people if all(any(_close(w, pw) for pw in _norm(p)) for w in words)]


def people_list(project=None):
    """«Люди»: faol xodimlar, loyiha shartnomalari va avval ishlatilgan kontragentlar."""
    from apps.accounts.models import User
    from apps.pult.models import Contract, OperationInfo

    names = set(User.objects.filter(is_active=True).exclude(full_name="").values_list("full_name", flat=True))
    contracts = Contract.objects.all() if project is None else Contract.objects.filter(project=project)
    names.update(contracts.values_list("name", flat=True))
    names.update(OperationInfo.objects.exclude(counterparty="").values_list("counterparty", flat=True).distinct()[:2000])
    from apps.pult import sheets

    names.update(sheets.people())  # «Финансы GASTEC 2026» -> «Люди» (ТЗ: единственный источник людей)
    return sorted(n.strip() for n in names if n and n.strip())


def _project_choices(user, name):
    from apps.projects.permissions import visible_projects_for

    qs = visible_projects_for(user).exclude(status="completed")
    found = list(qs.filter(name__icontains=name.strip()).values_list("name", flat=True)[:MAX_CHOICES]) if name.strip() else []
    return found or list(qs.order_by("-created_at").values_list("name", flat=True)[:MAX_CHOICES])


def _open_contract(project, person):
    from apps.pult.models import Contract

    found = [c for c in Contract.objects.filter(project=project, status="Открыт").select_related("user")
             if person and (_norm(c.name) == _norm(person) or (c.user and _norm(c.user.full_name) == _norm(person)))]
    return found[0] if len(found) == 1 else None


def _next_step(user, lang, pending):
    """Kaznachey loyihani, keyin odamni aniqlaydi; hammasi aniq bo'lsa — tasdiq."""
    data = pending.payload
    if not data.get("_project_ok"):
        project = _find_project(user, data["project"])
        if project is None:
            choices = _project_choices(user, data["project"] or "")
            if not choices:
                return Reply(t("ag.project_unknown", lang, name=data["project"] or "—"))
            data["_choices"] = choices
            pending.save(update_fields=["payload"])
            buttons = [[(name[:40], f"ag:pj:{pending.pk}:{i}")] for i, name in enumerate(choices)]
            buttons.append([(t("ag.cancel", lang), f"ag:no:{pending.pk}")])
            followup = {"field": "choice", "choices": [(name, row[0][1]) for name, row in zip(choices, buttons)]}
            return Reply(t("ag.which_project", lang, name=data["project"] or "—"), buttons, followup=followup)
        data["project"], data["_project_ok"] = project.name, True
    from apps.projects.models import Project

    project = Project.objects.filter(name=data["project"]).first()
    if not data.get("_person_ok"):
        who = (data.get("counterparty") or "").strip()
        matches = match_people(who, people_list(project)) if who else []
        if who and len(matches) == 1:
            data["counterparty"], data["_person_ok"] = matches[0], True
        elif who:
            data["_choices"] = matches[:MAX_CHOICES]
            pending.save(update_fields=["payload"])
            buttons = [[(name[:40], f"ag:pp:{pending.pk}:{i}")] for i, name in enumerate(data["_choices"])]
            buttons.append([(t("ag.person_as_is", lang, name=who[:30]), f"ag:pp:{pending.pk}:x")])
            buttons.append([(t("ag.cancel", lang), f"ag:no:{pending.pk}")])
            key = "ag.which_person" if matches else "ag.person_unknown"
            choices = [(name, row[0][1]) for name, row in zip(data["_choices"], buttons)]
            return Reply(t(key, lang, name=who), buttons, followup={"field": "choice", "choices": choices})
        else:
            data["_person_ok"] = True
    contract = _open_contract(project, data.get("counterparty")) if project else None
    data["contract"] = contract.code if contract else ""
    if contract:
        data["_offset"] = _contract_offset(contract, float(data["amount"]), data["currency"])
    data.pop("_choices", None)
    pending.save(update_fields=["payload"])
    sign = "+" if data["direction"] == "in" else "−"
    summary = t("ag.project_summary", lang, sign=sign, money=_fmt(float(data["amount"]), data["currency"]),
                project=data["project"], who=data["counterparty"] or "—", cat=data["project_category"],
                date=_date(data["date"]).strftime("%d.%m.%Y"))
    if data.get("note"):
        # Izoh kartada ko'rinsin — o'rgatilgan qoidalar (masalan «izohga loyiha nomini yoz») tekshirilsin
        summary += "\n" + t("ag.note_line", lang, note=data["note"])
    if contract:
        summary += "\n" + t("ag.contract_linked", lang, code=contract.code, name=contract.name)
    from apps.pult.services import PultError
    try:
        _check_payment(data, contract)
    except PultError as exc:
        return Reply(f"⚠️ {exc.message}")
    return Reply(summary, _confirm_buttons(lang, pending))


def _choose(user, lang, pending_id, step, value):
    """ag:pj:<id>:<n> — loyiha tanlandi; ag:pp:<id>:<n|x> — odam tanlandi."""
    with transaction.atomic():
        pending = PendingAction.objects.select_for_update().filter(
            pk=pending_id, user=user, kind="project_operation", done_at__isnull=True,
            created_at__gte=timezone.now() - PENDING_TTL).first()
        if pending is None:
            return Reply(t("pd.expired", lang))
        data, choices = pending.payload, pending.payload.get("_choices") or []
        project_known = bool(data.get("_project_ok"))
        if (step == "pj" and project_known) or (step == "pp" and (not project_known or data.get("_person_ok"))):
            return Reply(t("pd.expired", lang))
        if step == "pp" and value == "x":
            data["_person_ok"] = True
        elif value.isdigit() and int(value) < len(choices):
            key = "project" if step == "pj" else "counterparty"
            data[key], data[f"_{'project' if step == 'pj' else 'person'}_ok"] = choices[int(value)], True
        else:
            return Reply(t("pd.expired", lang))
        pending.save(update_fields=["payload"])
        return _next_step(user, lang, pending)


def _contract_offset(contract, amount, currency):
    from apps.pult.finance import usd_rate

    if contract.currency == currency:
        return amount
    rate = usd_rate() or 0
    if not rate:
        return None
    return amount / rate if contract.currency == "USD" else amount * rate


def person_report(user, lang, text):
    """Kaznachey: «Отчёт по Иванову» — odam bo'yicha to'lovlar va shartnomalar."""
    from apps.finance.models import RecordStatus
    from apps.pult.finance import contract_paid
    from apps.pult.models import Contract, OperationInfo
    from apps.pult.services import is_boss

    people = people_list()
    found = []
    for word in _norm(text):
        if len(word) < 4:
            continue
        for name in match_people(word, people):
            if name not in found:
                found.append(name)
    if not found or not is_boss(user):
        return None  # pul hisoboti faqat rahbarga; boshqalar uchun oddiy chat javob beradi
    if len(found) > 1:
        return Reply(t("ag.report_which", lang, names="\n".join(f"• {n}" for n in found[:10])))
    name = found[0]
    ops = list(OperationInfo.objects.filter(counterparty__iexact=name).exclude(record__status=RecordStatus.CANCELLED)
               .select_related("record", "record__project").order_by("-record__date", "-number"))
    totals, projects = {}, {}
    for op in ops:
        r = op.record
        key = ("in" if r.signed_amount > 0 else "out", r.currency)
        totals[key] = totals.get(key, 0) + abs(r.amount)
        pkey = (r.project.name, r.currency)
        projects[pkey] = projects.get(pkey, 0) + r.signed_amount
    money = lambda d, cur: _fmt(d, cur)  # noqa: E731
    lines = [t("ag.report_head", lang, name=name, n=len(ops))]
    for direction in ("out", "in"):
        parts = [money(v, cur) for (d, cur), v in totals.items() if d == direction]
        if parts:
            lines.append(t(f"ag.report_{direction}", lang, money=", ".join(parts)))
    if projects:
        lines.append(t("ag.report_projects", lang))
        lines.extend(f"• {p}: {'+' if v > 0 else '−'}{money(abs(v), cur)}" for (p, cur), v in projects.items())
    if ops:
        lines.append(t("ag.report_last", lang))
        lines.extend(f"№{op.number} · {op.record.date:%d.%m.%Y} · {op.record.project.name} · "
                     f"{'+' if op.record.signed_amount > 0 else '−'}{money(op.record.amount, op.record.currency)}"
                     for op in ops[:8])
    contracts = [c for c in Contract.objects.select_related("project", "user")
                 if _norm(c.name) == _norm(name) or (c.user and _norm(c.user.full_name) == _norm(name))]
    for c in contracts:
        paid = contract_paid(c)
        lines.append(t("ag.report_contract", lang, code=c.code, project=c.project.name, total=money(c.amount, c.currency),
                       paid=money(paid, c.currency), rest=money(c.amount - paid, c.currency), status=c.status))
    return Reply("\n".join(lines))


def _project_balance(project):
    from apps.finance.models import FinancialRecord, RecordStatus, RecordType

    out = []
    for cur in ("UZS", "USD"):
        qs = FinancialRecord.objects.filter(project=project, currency=cur).exclude(status=RecordStatus.CANCELLED)
        income = qs.filter(type=RecordType.INCOME).aggregate(s=Sum("amount"))["s"] or 0
        spent = qs.exclude(type=RecordType.INCOME).aggregate(s=Sum("amount"))["s"] or 0
        if income or spent:
            out.append(_fmt(income - spent, cur))
    return ", ".join(out) or "0"


def save_office_expense(user, data, request=None):
    """Zavxoz: ofis xarajatini yozadi va jurnalga qo'shadi."""
    from apps.finance.models import AdministrativeExpense, FinanceCategory

    from . import journal

    stored = OFFICE_STORE.get(data.get("office_category"), "other")
    if stored not in ("rent", "supplies", "utilities", "tax", "other"):
        FinanceCategory.objects.get_or_create(name=stored, type="admin", defaults={"created_by": user})
    note = " · ".join(x for x in (data.get("counterparty"), data.get("note"), "Telegram") if x)
    expense = AdministrativeExpense.objects.create(
        category=stored, amount=float(data["amount"]), currency=data["currency"], period=data.get("period") or "once",
        date=_date(data.get("date")), note=note[:500], created_by=user,
    )
    money = _fmt(float(data["amount"]), data["currency"])
    journal.record(user, "quartermaster", "office_expense", f"🏢 {stored}: −{money} · {note[:120]}",
                   {"kind": "expense", "expense": str(expense.pk), "request": request.pk if request else None})
    return expense, money, stored


def _check_payment(data, contract):
    from apps.finance.models import FinancialRecord, RecordStatus, RecordType
    from apps.pult.finance import contract_paid
    from apps.pult.services import PultError
    from math import isclose, isfinite

    amount = float(data["amount"])
    if amount <= 0 or not isfinite(amount):
        raise PultError("Проверьте сумму операции.")
    if data.get("contract"):
        if not contract or contract.status != "Открыт" or contract.project.name != data["project"]:
            raise PultError("Проверьте договор и проект.")
        offset = _contract_offset(contract, amount, data["currency"])
        if not offset or not isfinite(offset) or offset <= 0 or not isclose(offset, data.get("_offset") or 0):
            raise PultError("Проверьте курс USD и повторите расчёт.")
        if round(contract_paid(contract) + offset - contract.amount, 2) > 0:
            raise PultError(f"Сумма превышает остаток по договору {contract.code}.")
    rows = FinancialRecord.objects.filter(
        project__name=data["project"], date=_date(data.get("date")), currency=data["currency"],
        amount=amount, pult_info__counterparty__iexact=data.get("counterparty", ""),
    ).exclude(status=RecordStatus.CANCELLED)
    same = rows.filter(type=RecordType.INCOME) if data["direction"] == "in" else rows.exclude(type=RecordType.INCOME)
    if same.exists():
        raise PultError("Такая операция уже есть. Проверьте дату, проект, контрагента и сумму.")


def _execute(pending):
    """Tasdiqlangan amalni bajaradi, natija matnini qaytaradi."""
    from apps.finance.models import FinancialRecord
    from apps.pult.finance import create_operations
    from apps.pult.models import Contract, OperationInfo

    from . import journal

    data, user = pending.payload, pending.user
    day = _date(data["date"])
    if pending.kind == "project_operation":
        amount = float(data["amount"])
        value = amount * (1 if data["direction"] == "in" else -1)
        row = {
            "date": day.isoformat(), "project": data["project"], "who": data["counterparty"],
            "cat": data["project_category"], "method": "Наличные" if data["method"] == "cash" else "Перечисление",
            "note": data["note"], ("usd" if data["currency"] == "USD" else "uzs"): value,
        }
        from apps.projects.models import Project
        from apps.pult.services import PultError

        matches = list(Project.objects.select_for_update().filter(name=data["project"])[:2])
        if len(matches) != 1:
            raise PultError("Проверьте проект.")
        project = matches[0]
        contract = Contract.objects.select_for_update().filter(code=data.get("contract")).first() if data.get("contract") else None
        _check_payment(data, contract)
        if contract is not None:
            row["contract"], row["offset"] = contract.code, _contract_offset(contract, amount, data["currency"])
        numbers = create_operations(user, [row])
        records = list(FinancialRecord.objects.filter(
            pk__in=OperationInfo.objects.filter(number__in=numbers).values("record")).values_list("pk", flat=True))
        sign = "+" if value > 0 else "−"
        journal.record(user, "treasurer", "project_operation",
                       f"💰 №{numbers[0]} {project.name}: {sign}{_fmt(amount, data['currency'])} · {data['counterparty'] or '—'}",
                       {"kind": "operation", "records": [str(pk) for pk in records]})
        return "project_saved", {"n": numbers[0], "project": project.name, "balance": _project_balance(project)}
    _expense, money, stored = save_office_expense(user, data)
    return "office_saved", {"money": money, "cat": stored}


_PENDING_AGENT = {"project_operation": "treasurer", "office_expense": "quartermaster"}


def confirm(user, data, lang="uz"):
    """Tugma «ag:ok:<id>» / «ag:no:<id>»; aniqlashtirish «ag:pj|pp:<id>:<n>»."""
    from apps.pult.services import PultError
    from apps.pult.services import is_boss

    from apps.accounts.models import can_confirm
    if not can_confirm(user):
        if user and user.is_active and user.role == user.Role.FINANCE:
            from .accounting import countersign
            return countersign(user, data, lang)
        return Reply(t("pd.expired", lang))
    parts = data.split(":")
    if (len(parts) == 4 and parts[0] == "ag" and parts[1] in ("pj", "pp") and user is not None):
        try:
            key = UUID(parts[2])
        except ValueError:
            return Reply(t("pd.expired", lang))
        if not is_boss(user):
            return Reply(t("ag.finance_denied", lang))
        return _choose(user, lang, key, parts[1], parts[3])
    if len(parts) != 3 or parts[0] != "ag" or parts[1] not in ("ok", "no") or user is None:
        return Reply(t("pd.expired", lang))
    try:
        key = UUID(parts[2])
    except ValueError:
        return Reply(t("pd.expired", lang))
    available = PendingAction.objects.filter(
        pk=key, user=user, done_at__isnull=True,
        created_at__gte=timezone.now() - PENDING_TTL,
    )
    try:
        with transaction.atomic():
            if not available.update(done_at=timezone.now()):
                return Reply(t("pd.expired", lang))
            pending = PendingAction.objects.get(pk=key)
            if parts[1] == "no":
                # Bekor qilish — agent xato tushungan bo'lishi mumkin: o'rgatishni taklif qilamiz.
                agent = _PENDING_AGENT.get(pending.kind, "chat")
                return Reply(t("ag.cancelled_teach", lang),
                             [[(t("agent.btn_teach", lang), f"ai:t:{agent}")]], agent=agent)
            if pending.kind in ("task_create", "task_status"):
                from .agent_tools import apply_task_proposal
                return Reply(apply_task_proposal(pending, lang))
            if pending.kind not in ("project_operation", "office_expense") or not is_boss(user):
                return Reply(t("ag.finance_denied", lang))
            if pending.kind == "project_operation" and not (pending.payload.get("_project_ok", True)
                                                            and pending.payload.get("_person_ok", True)):
                transaction.set_rollback(True)
                return Reply(t("pd.expired", lang))
            from .accounting import queue_review
            waiting = queue_review(user, pending.kind, pending.payload, lang)
            if waiting:
                return waiting
            key, fmt = _execute(pending)
    except PultError as exc:
        return Reply(f"⚠️ {exc.message}")
    return Reply(t(f"ag.{key}", lang, **fmt))


# ---------------------------------------------------------------- Arxivarius

def _discipline_filter(code):
    """AI fan kodini lotincha beradi («AR», «KJ»), platformada esa kirillcha («АР», «КЖ»):
    Pult'dagi kabi bitta fanga keltiramiz (apps/pult/plan.canonical_code)."""
    from apps.accounts.models import Discipline
    from apps.pult.plan import canonical_code, latin_code

    # Bazada bitta fan ikki yozilishda bo'lishi mumkin («AR» seed va «АР» qo'lda) — hammasini olamiz.
    key = latin_code(code)
    codes = {str(code).strip(), canonical_code(code)}
    for d in Discipline.objects.select_related("pult_config"):
        cfg = getattr(d, "pult_config", None)
        if key and key in (latin_code(d.code), latin_code(cfg.latin_code) if cfg else ""):
            codes.add(d.code)
    q = Q()
    for c in codes:
        q |= Q(section__discipline__code__iexact=c)
    return q


def _archive(user, lang, text, *, history=None, data=None):
    from apps.accounts.models import User
    from apps.documents.models import Document
    from apps.documents.tasks import send_documents_to_telegram

    if data is None:
        data = ask_json(prompts.ARCHIVIST + _memory_rules(user, "archivist"), _context(user, text, history),
                        prompts.ARCHIVIST_SCHEMA, agent="archivist", max_tokens=300)
    if not data:
        return Reply(t("ag.not_understood", lang))
    project = _find_project(user, data["project"])
    if project is None:
        return Reply(t("ag.project_unknown", lang, name=data["project"] or "—"),
                     followup=_file_followup("project", data, "archivist", text))
    docs = Document.objects.filter(project=project).exclude(file="").exclude(file__isnull=True)
    if data["object"]:
        o = data["object"]
        docs = docs.filter(Q(section__sub_object__name__icontains=o) | Q(section__sub_object__parent__name__icontains=o))
    if data["discipline"]:
        docs = docs.filter(_discipline_filter(data["discipline"]))
    ids = [str(pk) for pk in docs.values_list("pk", flat=True)[:500]]
    if not ids:
        return Reply(t("ag.no_files", lang))
    recipient = user
    if data["recipient"]:
        people = User.objects.filter(is_active=True)
        found = list(people.filter(full_name__iexact=data["recipient"])[:2])
        if not found:
            found = list(people.filter(full_name__icontains=data["recipient"])[:2])
        if len(found) != 1:
            return Reply(t("ag.recipient_unknown", lang, name=data["recipient"]),
                         followup=_file_followup("recipient", data, "archivist", text))
        recipient = found[0]
    if not recipient.telegram_chat_id:
        return Reply(t("ag.recipient_no_tg", lang, name=recipient.full_name))
    send_documents_to_telegram.delay(str(user.pk), str(recipient.pk), ids)
    from . import journal

    journal.record(user, "archivist", "send_files", f"🗄 {project.name}: {len(ids)} → {recipient.full_name}")
    return Reply(t("ag.files_sending", lang, count=len(ids), name=recipient.full_name))


# ---------------------------------------------------------------- Ishchi kompyuter agentlari

MAX_JOBS = 30


def _worker(user, lang, text, agent, *, history=None, data=None):
    """Tarjimon / Pechatnik-Shtampovshik / Normokontrol — fayllar uchun ish
    navbatga qo'yiladi; Sekretar — xat qoralamasi (secretary.py)."""
    from apps.documents.services import file_basename
    from apps.worker.models import JobKind
    from apps.worker.services import accepts, create_job, online_kinds

    if agent == "secretary":
        from .secretary import draft

        return draft(user, text, lang, history=history)
    if data is None:
        data = ask_json(prompts.WORKER_REQUEST + _memory_rules(user, agent), _context(user, text, history),
                        prompts.WORKER_REQUEST_SCHEMA, agent=agent, max_tokens=300)
    if not data:
        return Reply(t("ag.not_understood", lang))
    project = _find_project(user, data["project"])
    if project is None:
        return Reply(t("ag.project_unknown", lang, name=data["project"] or "—"),
                     followup=_file_followup("project", data, agent, text))
    if agent == "translator" and not data["target_lang"]:
        return Reply(t("ag.which_lang", lang), followup=_file_followup("target_lang", data, agent, text))
    docs = project.documents.exclude(file="").exclude(file__isnull=True)
    if data["object"]:
        o = data["object"]
        docs = docs.filter(Q(section__sub_object__name__icontains=o) | Q(section__sub_object__parent__name__icontains=o))
    if data["discipline"]:
        docs = docs.filter(_discipline_filter(data["discipline"]))
    if data["file"]:
        docs = docs.filter(Q(original_name__icontains=data["file"]) | Q(name__icontains=data["file"]))
    kinds = {
        "drawing_pipeline": (JobKind.DWG_TRANSLATE,),
        "gost": (JobKind.GOST_FORMAT,),
        "translator": (JobKind.DWG_TRANSLATE, JobKind.XLSX_TRANSLATE),
        "printer": printer_kinds(text),
        "norm_control": (JobKind.NORM_CONTROL,),
    }[agent]
    # Keep unqualified project-wide print commands scoped to drawings.
    if agent == "printer" and not data["file"] and len(kinds) > 1:
        kinds = (JobKind.DWG_PRINT,)
    jobs = []
    for doc in docs[:200]:
        kind = next((k for k in kinds if accepts(k, file_basename(doc))), None)
        if kind is None or not doc.versions.exists():
            continue
        if agent == "drawing_pipeline":
            jobs.append(create_job(kind, doc, user, params={"target_lang": "ru", "preserve_english": True},
                                   then="drawing_pipeline"))
        elif kind == JobKind.DOCX_TO_PDF:
            jobs.append(create_job(kind, doc, user, params={"separate_output": True}))
        else:
            jobs.append(create_job(kind, doc, user,
                                   params={"target_lang": data["target_lang"]} if agent == "translator" else {}))
        if len(jobs) >= MAX_JOBS:
            break
    created = len(jobs)
    if not created:
        return Reply(t("ag.no_files", lang))
    from . import journal

    journal.record(user, agent, "worker_jobs", f"🏭 {project.name}: {created} × {jobs[0].get_kind_display()}",
                   {"kind": "jobs", "jobs": [str(j.pk) for j in jobs]})
    online = {job.kind for job in jobs}.issubset(online_kinds())
    return Reply(t("ag.jobs_queued" if online else "ag.jobs_queued_offline", lang, count=created))
