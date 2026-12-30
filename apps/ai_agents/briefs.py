"""Read-only calculations and drafts for the coordinator. No tool calls or audit writes."""
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from apps.documents.models import Document
from apps.documents.services import file_basename
from apps.finance.models import FinancialRecord, RecordStatus, RecordType
from apps.projects.models import Project
from apps.projects.permissions import visible_projects_for
from apps.pult.models import WorkflowStatus
from apps.tasks.models import Task

from .printing import word_pdf


def normalize(text):
    return re.sub(r"[’‘ʻʼ`]", "'", text.casefold().replace("\xa0", " ").replace("\u202f", " "))


def intent(text):
    """Use the requested output, before matching individual words in a list."""
    s = normalize(text)
    if re.search(r"umumiy hisobot|rahbar uchun.*hisobot|сводный отч[её]т", s):
        return "overview"
    if re.search(r"\d+\s*ta\s+(?:vazifa|topshiriq)", s) and ("reja" in s or "tayyorla" in s or "taqsimla" in s):
        return "dispatcher"
    if "tarjima" in s and (":" in s or "atama" in s):
        return "translator"
    if "arxiv" in s and re.search(r"top|qidir|izla", s):
        return "archivist"
    if "xat" in s and re.search(r"xat (loyiha|qoralama)|rasmiy xat", s):
        return "secretary"
    if re.search(r"smeta|xarid", s) and re.search(r"\d+\s*(pachka|ta\b|dona|kg|quti)", s):
        return "quartermaster"
    if re.search(r"budjet|byudjet|budget|qoldiq", s) and re.search(r"\d", s):
        return "treasurer"
    if re.search(r"samaradorli[kg]|reyting|рейтинг", s):
        return "kpi"
    if re.search(r"norm[ao ]*kontrol|нормоконтрол", s):
        return "norm_control"
    if re.search(r"\bgost\b|гост", s):
        return "gost"
    if word_pdf(s):
        return "printer"
    if "pdf" in s and re.search(r"layout|birlashtir|chiqar|formatiga", s):
        return "printer"
    return ""


def restricted(text):
    return bool(re.search(
        r"yozma|saqlama|o'zgartirma|yuborma|tasdiq\w*\s+kut|imzolama|не (?:записывай|сохраняй|отправляй|меняй)",
        normalize(text)))


def project_name(text):
    match = re.search(r"(.+?)\s+loyiha\w*", text, re.I)
    return match[1].strip(' «»"') if match else "[Loyiha nomi]"


def schedule(text, today, *, project=None):
    number = re.search(r"(\d+)\s*ta\s+(?:vazifa|topshiriq)", text, re.I)
    span = re.search(r"(\d+)\s*kun", text, re.I)
    names = re.split(r"[,.]\s*|\s+va\s+", text.partition(":")[2].split(".")[0].strip(), flags=re.I)
    if not number or not span or not 1 <= int(span[1]) <= 365 or len(names) != int(number[1]) or not all(names):
        raise ValueError("Vazifalar soni, ikki nuqtadan keyin nomlari va kunlar sonini kiriting.")
    days = int(span[1])
    name = project.name if project else project_name(text)
    lines = [f"{name} · {days} kunlik reja (bugundan)"]
    for i, name in enumerate(names):
        start = today + timedelta(days=i * days // len(names))
        end = today + timedelta(days=max(i * days // len(names), (i + 1) * days // len(names) - 1))
        dates = f"{start:%d.%m.%Y}" if start == end else f"{start:%d.%m} – {end:%d.%m.%Y}"
        lines.append(f"{i+1}. {dates} · {name}")
    lines.append("Tasdiqlash kutilmoqda. Loyiha va vazifalar yaratilmagan.")
    return "\n".join(lines)


def letter(text, *, project=None):
    project = project.name if project else project_name(text)
    return (f"Buyurtmachiga · {project}\nMavzu: loyiha hujjatlarini kelishish\n\n"
            "Hurmatli buyurtmachi!\n\n"
            f"«{project}» loyihasi bo‘yicha tayyorlangan loyiha hujjatlarini ko‘rib chiqib, "
            "kelishishingizni so‘raymiz. E’tiroz yoki takliflaringiz bo‘lsa, tegishli bo‘lim va "
            "varaq raqamini ko‘rsatgan holda yozma ravishda yuborishingizni so‘raymiz. "
            "E’tirozlar bo‘lmasa, hujjatlar kelishilganini yozma ravishda tasdiqlashingizni so‘raymiz."
            "\n\nHurmat bilan,\n[GASTEC vakili, lavozimi va F.I.Sh.]")


NUMBER = r"(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d+)?"
PRICE = rf"({NUMBER})\s*(mln|million|ming|mlrd|milliard)?\s*so'?m"
SCALE = {"ming": 1000, "mln": 10**6, "million": 10**6, "mlrd": 10**9, "milliard": 10**9}


def money(value):
    return f"{value:,.2f}".removesuffix(".00").replace(",", " ")


def price(raw, scale):
    return Decimal(raw.replace(" ", "").replace(",", ".")) * SCALE.get(scale, 1)


def budget(text):
    s = normalize(text)
    amounts = list(re.finditer(PRICE, s))
    if len(amounts) < 2 or not re.search(r"budjet|byudjet|budget", s):
        raise ValueError("Avval budjetni, so‘ng har bir xarajatni so‘mda yozing.")
    total, *costs = [price(*m.groups()) for m in amounts]
    return (f"Budjet: {money(total)} so‘m\nXarajatlar: " + " + ".join(map(money, costs))
            + f" = {money(sum(costs))} so‘m\nQoldiq: {money(total-sum(costs))} so‘m")


def estimate(text):
    s = normalize(text)
    pattern = rf"(\d+)\s*(pachka|ta\b|dona|kg|quti)\s+(.+?)\s+{PRICE}"
    parts = re.split(r",\s+|\s+va\s+", s)
    rows = [re.search(pattern, p) for p in parts]
    if not all(rows):
        raise ValueError("Har bir mahsulotning miqdori, nomi va dona narxini so‘mda yozing.")
    total, lines = Decimal(0), []
    for row in rows:
        count, unit, name, raw, scale = row.groups()
        cost = price(raw, scale)
        subtotal = int(count) * cost
        total += subtotal
        lines.append(f"{name.capitalize()} · {count} {unit} × {money(cost)} = {money(subtotal)} so‘m")
    return "\n".join(lines + [f"Jami: {money(total)} so‘m"])


GLOSSARY = {
    "газопровод": ("Gaz quvuri", "Gas pipeline"),
    "газопровод высокого давления": ("Yuqori bosimli gaz quvuri", "High-pressure gas pipeline"),
    "газопровод низкого давления": ("Past bosimli gaz quvuri", "Low-pressure gas pipeline"),
    "газопровод среднего давления": ("O‘rta bosimli gaz quvuri", "Medium-pressure gas pipeline"),
    "запорная арматура": ("Berkitish armaturasi", "Shut-off valves"),
    "регулятор давления": ("Bosim rostlagichi", "Pressure regulator"),
    "узел учета газа": ("Gazni hisobga olish uzeli", "Gas metering unit"),
    "счетчик газа": ("Gaz hisoblagichi", "Gas meter"),
    "газоснабжение": ("Gaz ta’minoti", "Gas supply"),
    "предохранительный клапан": ("Saqlagich klapan", "Safety valve"),
}


def translate(text):
    terms = [t.strip(" .") for t in text.partition(":")[2].split(",") if t.strip(" .")]
    if not terms:
        raise ValueError("Atamalarni ikki nuqtadan keyin vergul bilan ajratib yozing.")
    rows = ["Asl atama · O‘zbekcha · English"]
    missing = False
    for term in terms:
        pair = GLOSSARY.get(normalize(term).replace("ё", "е"))
        missing |= not pair
        rows.append(term + " — " + (" · ".join(pair) if pair else "Mahalliy lug‘atda yo‘q"))
    return "\n".join(rows), missing


def search_archive(user, text, *, project=None):
    s = normalize(text)
    count = re.search(r"(\d+)\s*(?:ta|dona)", s)
    limit = max(1, min(int(count[1]), 50)) if count else 5
    topic = re.search(r"arxivdan\s+(.+?)\s+(?:bilan|haqida|bo'yicha|mavzusi)", s)
    if not topic:
        raise ValueError("Arxivdan qidiriladigan mavzuni ko‘rsating.")
    keys = [topic[1]]
    if re.search(r"\bgaz\b|газ", topic[1]):
        keys = ["gaz ta", "gazta", "gaz_ta", "gaz-ta", "gaz quvur", "gaz_quvur", "gazoprovod",
                "газоснаб", "газопровод", "газ та", "газ тар", "gas supply", "gas pipeline"]
    docs = Document.objects.filter(project__in=visible_projects_for(user)).select_related(
        "project", "section__discipline", "section__sub_object").order_by("-updated_at", "pk")
    if project:
        docs = docs.filter(project=project)
    found = []
    for doc in docs.iterator():
        section = doc.section
        fields = [doc.name, doc.original_name, doc.file.name, doc.project.name, doc.doc_type]
        if section:
            fields.extend([section.name, section.discipline.name, getattr(section.sub_object, "name", "")])
        values = [normalize(value) for value in fields if value]
        if any(key in value for value in values for key in keys):
            found.append({"pk": doc.pk, "name": file_basename(doc) if doc.file or doc.original_name else doc.name,
                          "date": doc.updated_at, "download": bool(doc.file)})
        if len(found) >= limit:
            break
    return found


def performance(user, today, days, *, project=None):
    start = today - timedelta(days=days-1)
    rows = {}
    tasks = Task.objects.filter(project__in=visible_projects_for(user), created_at__date__lte=today).exclude(
        workflow__status__in=[WorkflowStatus.CANCELLED, WorkflowStatus.DRAFT]
    ).select_related("workflow", "assignee", "project")
    if project:
        tasks = tasks.filter(project=project)
    estimated = False
    for task in tasks:
        wf = getattr(task, "workflow", None)
        closed = task.status in (Task.Status.APPROVED, Task.Status.COMPLETED)
        finish = wf.finished_at if wf and closed else None
        if closed:
            day = finish or timezone.localdate(task.updated_at)
            if not start <= day <= today:
                continue
            estimated |= finish is None
        name = task.assignee.full_name if task.assignee_id else "Biriktirilmagan"
        row = rows.setdefault(task.assignee_id, {"name": name, "done": [], "late": [], "open": []})
        label = f"{task.project.name} / {task.title}"
        row["done" if closed else "open"].append(label)
        if task.deadline and ((closed and finish and finish > task.deadline) or (not closed and task.deadline < today)):
            row["late"].append(f"{label} ({task.deadline:%d.%m})")
    def score(row):
        return len(row["done"]) / (len(row["done"]) + len(row["open"]))
    unassigned = rows.pop(None, None)
    ranked = sorted(rows.values(), key=lambda r: (-score(r), len(r["late"]), r["name"]))
    lines = [f"{start:%d.%m.%Y} – {today:%d.%m.%Y}",
             "Reyting: davrda yakunlangan / (davrda yakunlangan + hozir ochiq). Teng ulushda kechikishi kam xodim yuqorida.",
             "Kechikkanlar bajarilgan yoki ochiq vazifalar ichida ham hisoblanadi."]
    if estimated:
        lines.append("Yakun sanasi yo‘q ishlar uchun oxirgi yangilanish sanasi olindi. Ularning kechikishi baholanmadi.")
    if unassigned:
        ranked.append(unassigned)
    for index, row in enumerate(ranked, 1):
        rank = f"{index}. " if row is not unassigned else ""
        lines.append(f"{rank}{row['name']} · {score(row):.0%} · bajarilgan {len(row['done'])}, "
                     f"kechikkan {len(row['late'])}, ochiq {len(row['open'])}")
    details = []
    for key, title in [("done", "Bajarilgan"), ("late", "Kechiktirilgan"), ("open", "Tugallanmagan")]:
        entries = [f"• {r['name']} — {item}" for r in ranked for item in r[key]]
        details.extend([f"{title} ({len(entries)})", *entries])
    return "\n".join(lines + details)


def overview(user, today, *, project=None):
    projects = visible_projects_for(user)
    if project:
        projects = projects.filter(pk=project.pk)
    lines = [f"Rahbar hisoboti · {today:%d.%m.%Y}", performance(user, today, 1, project=project)]
    amounts = defaultdict(lambda: defaultdict(Decimal))
    posted = FinancialRecord.objects.filter(project__in=projects).exclude(status=RecordStatus.CANCELLED)
    totals = posted.order_by().values_list("currency", "status", "date", "type").annotate(total=Sum("amount"))
    for currency, status, date, kind, value in totals:
        val = Decimal(str(value))
        incoming = kind == RecordType.INCOME
        if status == RecordStatus.PENDING:
            amounts[currency]["receivable" if incoming else "payable"] += val
        elif date <= today:
            amounts[currency]["net"] += val if incoming else -val
            if date == today:
                amounts[currency]["income" if incoming else "expense"] += val
    lines.append("Moliya · tasdiqlangan operatsiyalar")
    if not amounts:
        lines.append("Moliyaviy yozuvlar yo‘q.")
    for cur, a in sorted(amounts.items()):
        lines.append(f"{cur} · bugun kirim {money(a['income'])}, chiqim {money(a['expense'])}, "
                     f"bugungacha sof oqim {money(a['net'])}. Kutilayotgan tushum {money(a['receivable'])}, "
                     f"to‘lov {money(a['payable'])}.")
        if a["payable"] or a["receivable"]:
            lines.append("Tavsiya: moliya bo‘limi kutilayotgan operatsiyalarni shartnoma va hisoblar bilan solishtirsin.")
        if a["net"] < a["payable"]:
            lines.append("Tavsiya: yaqin to‘lovlardan oldin bank qoldig‘i va tushum sanalarini tekshiring.")
    for rec in posted.filter(status=RecordStatus.PENDING).select_related("project").order_by("date"):
        lines.append(f"• {rec.date:%d.%m.%Y} · {rec.project.name} · {rec.get_type_display()} · "
                     f"{money(rec.amount)} {rec.currency} · {rec.description or '—'}")
    issues = []
    for p in projects.filter(Q(status=Project.Status.ON_HOLD) | Q(status=Project.Status.ACTIVE, deadline__lt=today)):
        if p.status == Project.Status.ON_HOLD:
            issues.append(f"{p.name} · to‘xtatilgan. GIP to‘siqni aniqlab, qayta boshlash sanasini kelishsin.")
        if p.deadline and p.deadline < today:
            issues.append(f"{p.name} · loyiha muddati o‘tgan. Qolgan bosqichlarni qayta rejalashtiring.")
    overdue = Task.objects.filter(project__in=projects, deadline__lt=today).exclude(
        status__in=[Task.Status.COMPLETED, Task.Status.APPROVED]).exclude(
        workflow__status__in=[WorkflowStatus.DRAFT, WorkflowStatus.CANCELLED]).select_related("project")
    for task in overdue:
        issues.append(f"{task.project.name} / {task.title} · {(today-task.deadline).days} kun kechikkan. "
                      "GIP bugun ijrochi bilan sabab va yangi muddatni belgilasin.")
    lines.append("Muammoli loyihalar va choralar")
    return "\n".join(lines + (issues or ["Kechikkan yoki to‘xtatilgan loyiha aniqlanmadi."]))
