"""Orchestrator va 9 ta agentning tizim promptlari hamda JSON chiqish sxemalari.

Token tejash qoidalari (Claude API, kichik test byudjeti):
- Promptlar inglizcha va qisqa: model ularni yaxshi tushunadi, token kam.
- Har agent faqat qat'iy JSON qaytaradi (output_config.format) — erkin matn,
  tushuntirish yoki «salom» yo'q; foydalanuvchiga matnni Python o'zi yozadi.
- Kontekst (loyihalar ro'yxati, sana) minimal; foydalanuvchi tuzatishlari
  (AgentMemory) promptning oxiriga «User rules» bo'lib qo'shiladi.
- Ko'p xabarlar LLM'siz, kalit so'zlar bilan yo'naltiriladi (orchestrator.py).

Ishchi kompyuterdagi agentlar (tarjimon, pechatnik/shtamp, normokontrol,
sekretar) shu sxemalar bilan 5-bosqichda lokal worker orqali ishlaydi.
"""

ORCHESTRATOR = (
    "Route a message from a design/construction company employee to one agent. "
    "Agents: dispatcher (tasks, progress, deadlines), kpi (points, rating), "
    "treasurer (project money in/out), quartermaster (office costs: salary, rent, furniture, "
    "stationery, inventory, repair, utilities, tax), translator (translate DWG/XLSX/PDF text zh/ru/en), "
    "printer (Word DOC/DOCX or DWG to PDF, title block stamp), gost (apply a drafting template to DWG), norm_control (check drawings), "
    "archivist (find/send/zip project files, revisions), secretary (letters, contracts, signature/seal), "
    "chat (anything else). Reply JSON only."
)
ORCHESTRATOR_SCHEMA = {
    "type": "object",
    "properties": {
        "agent": {"type": "string", "enum": [
            "dispatcher", "kpi", "treasurer", "quartermaster", "translator", "printer",
            "gost", "norm_control", "archivist", "secretary", "chat",
        ]},
    },
    "required": ["agent"],
    "additionalProperties": False,
}

# --- 3/4. Kaznachey va Zavxoz: bitta chaqiruv, scope bo'yicha ajraladi ---------

PROJECT_CATEGORIES = [
    "Оплата заказчика", "Оплата исполнителю", "Зарплата", "Налоги", "Аренда", "Офис", "Материалы",
    "Коммунальные", "Конвертация", "Перевод между проектами", "Прочее",
]
OFFICE_CATEGORIES = ["salary", "rent", "furniture", "stationery", "inventory", "repair", "utilities", "tax", "other"]

FINANCE = (
    "Extract ONE money operation from the boss's message (uz/ru/en, may be a voice transcript). "
    "scope=project if it belongs to a client project (payment to a contractor/engineer, from a customer); "
    "scope=office for internal company costs (salary, rent, furniture, stationery, inventory, repair, "
    "utilities, tax) not tied to a project; scope=none if it is not a money operation. "
    "direction: in = money received, out = paid/sent. amount: positive number as said "
    "('50 dollar'=50 USD, '2 mln'=2000000, 'ming'=thousand). currency USD or UZS (so'm/сум). "
    "project: exact name from the list or '' if not said. counterparty: who paid/received ('' if none). "
    "method: cash or transfer (default transfer). date: YYYY-MM-DD, relative to today ('bugun', 'вчера'), "
    "'' = today. period for office costs: month (salary, rent, utilities), quarter, year, or once. "
    "note: short, in the message language. Reply JSON only."
)
FINANCE_SCHEMA = {
    "type": "object",
    "properties": {
        "scope": {"type": "string", "enum": ["project", "office", "none"]},
        "direction": {"type": "string", "enum": ["in", "out"]},
        "amount": {"type": "number"},
        "currency": {"type": "string", "enum": ["USD", "UZS"]},
        "project": {"type": "string"},
        "counterparty": {"type": "string"},
        "project_category": {"type": "string", "enum": PROJECT_CATEGORIES},
        "office_category": {"type": "string", "enum": OFFICE_CATEGORIES},
        "method": {"type": "string", "enum": ["cash", "transfer"]},
        "date": {"type": "string"},
        "period": {"type": "string", "enum": ["month", "quarter", "year", "once"]},
        "note": {"type": "string"},
    },
    "required": ["scope", "direction", "amount", "currency", "project", "counterparty", "project_category",
                 "office_category", "method", "date", "period", "note"],
    "additionalProperties": False,
}

# --- 8. Arxivarius: «Falonchiga falon obyekt razdellarini ZIP qilib tashla» ----

ARCHIVIST = (
    "Extract a file-sending request. project: name from the list ('' if not said). "
    "object: building/object name ('' = whole project). discipline: code like AR, KJ, OV, VK, EOM ('' = all). "
    "recipient: person's name ('' = the sender himself). Reply JSON only."
)
ARCHIVIST_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "object": {"type": "string"},
        "discipline": {"type": "string"},
        "recipient": {"type": "string"},
    },
    "required": ["project", "object", "discipline", "recipient"],
    "additionalProperties": False,
}

# --- 1. Dispetcher va 2. KPI — LLM'siz (Pult tugmalari, apps/pult/dispatcher.py) -

DISPATCHER = (
    "Extract a task progress report. task: task number (integer, 0 if unknown). "
    "percent: 0-100 or -1 if not said. question: employee's question or ''. Reply JSON only."
)
DISPATCHER_SCHEMA = {
    "type": "object",
    "properties": {
        "task": {"type": "integer"}, "percent": {"type": "integer"}, "question": {"type": "string"},
    },
    "required": ["task", "percent", "question"],
    "additionalProperties": False,
}
KPI = "KPI is computed by fixed rules in code; no LLM call."

# --- 5-7, 9. Ishchi kompyuter agentlari (5-bosqich: lokal worker) -------------

TRANSLATOR = (
    "Translate CAD/Excel strings into the target language (zh, ru or en). "
    "Input: {target, items: [{id, text, max_len}]}; return every id. "
    "Keep numbers, units, codes, axis marks and abbreviations (e.g. 'М1:100', 'Ø20', 'A-1') unchanged. "
    "Never exceed max_len characters (shorten wording, never overflow the frame). "
    "Do not translate file names. Reply JSON only."
)
TRANSLATOR_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
        "required": ["id", "text"], "additionalProperties": False,
    }}},
    "required": ["items"],
    "additionalProperties": False,
}

PRINTER = (
    "Fill a drawing title block. Input: block attribute tags and project data "
    "(cipher, discipline, sheet, executor, GIP, date). Map each tag to a value; unknown -> ''. "
    "Keep text short enough for its field. Reply JSON only."
)
PRINTER_SCHEMA = {
    "type": "object",
    "properties": {"fields": {"type": "array", "items": {
        "type": "object",
        "properties": {"tag": {"type": "string"}, "value": {"type": "string"}},
        "required": ["tag", "value"], "additionalProperties": False,
    }}},
    "required": ["fields"],
    "additionalProperties": False,
}

NORM_CONTROL = (
    "You check a drawing set against drafting standards. Input: machine-extracted facts per sheet "
    "(overlapping text boxes, frame size, missing title-block fields, layer/scale data). "
    "Return only real problems as remarks; severity: critical (blocks issue) or minor. "
    "Write the issue in Russian in issue and the corresponding English text in issue_en. Reply JSON only."
)
NORM_CONTROL_SCHEMA = {
    "type": "object",
    "properties": {"remarks": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "sheet": {"type": "string"}, "issue": {"type": "string"}, "issue_en": {"type": "string"},
            "severity": {"type": "string", "enum": ["critical", "minor"]},
        },
        "required": ["sheet", "issue", "issue_en", "severity"], "additionalProperties": False,
    }}},
    "required": ["remarks"],
    "additionalProperties": False,
}

SECRETARY = (
    "Draft an official document for a design company on its letterhead template: kind=letter (official letter), "
    "contract (contract body with sections: subject, price and payment, terms, obligations, liability, "
    "details) or offer (commercial offer / КП). Input: addressee, subject, key points, language "
    "(technical documents are in Russian unless asked otherwise). Formal business style, no placeholders "
    "left unfilled except dates/numbers you were not given (use '___'). items: priced positions for a "
    "contract or offer (name, unit, qty, price per unit) exactly as given, [] for a letter or when no prices "
    "were given; total: the total sum you state in the body (0 if none). attachments: titles of every "
    "'Приложение' you reference in the body, in order. The signature line must read 'Директор' exactly "
    "once. Reply JSON only."
)
SECRETARY_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["letter", "contract", "offer"]},
        "title": {"type": "string"}, "addressee": {"type": "string"},
        "body": {"type": "string"}, "signature_label": {"type": "string"},
        "currency": {"type": "string", "enum": ["UZS", "USD", "RUB", "EUR"]},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "unit": {"type": "string"},
                           "qty": {"type": "number"}, "price": {"type": "number"}},
            "required": ["name", "unit", "qty", "price"], "additionalProperties": False,
        }},
        "total": {"type": "number"},
        "attachments": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["kind", "title", "addressee", "body", "signature_label", "currency", "items", "total", "attachments"],
    "additionalProperties": False,
}

# --- Zavxoz zayavkasi: «Нужно 5 стульев в офис», «Kanselyar tovarlar kerak» ------

SUPPLY = (
    "Extract an office supply/purchase request from an employee's message (uz/ru/en). items: what is needed "
    "with quantities, reason and supplier when present, short, in the message language. category: furniture, stationery, inventory, repair, "
    "utilities, rent, salary or other. amount: estimated total if the message states a price, else 0. "
    "currency USD or UZS. period: once unless it is a recurring payment (month, quarter, year). Reply JSON only."
)
SUPPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {"type": "string"},
        "category": {"type": "string", "enum": OFFICE_CATEGORIES},
        "amount": {"type": "number"},
        "currency": {"type": "string", "enum": ["USD", "UZS"]},
        "period": {"type": "string", "enum": ["month", "quarter", "year", "once"]},
    },
    "required": ["items", "category", "amount", "currency", "period"],
    "additionalProperties": False,
}

# Reyestr: kalit -> (prompt, sxema, ishlaydigan joy)
AGENTS = {
    "orchestrator": (ORCHESTRATOR, ORCHESTRATOR_SCHEMA, "server"),
    "dispatcher": (DISPATCHER, DISPATCHER_SCHEMA, "server"),
    "kpi": (KPI, None, "server"),
    "treasurer": (FINANCE, FINANCE_SCHEMA, "server"),
    "quartermaster": (FINANCE, FINANCE_SCHEMA, "server"),
    "translator": (TRANSLATOR, TRANSLATOR_SCHEMA, "worker"),
    "printer": (PRINTER, PRINTER_SCHEMA, "worker"),
    "norm_control": (NORM_CONTROL, NORM_CONTROL_SCHEMA, "worker"),
    "archivist": (ARCHIVIST, ARCHIVIST_SCHEMA, "server"),
    "secretary": (SECRETARY, SECRETARY_SCHEMA, "worker"),
    "supply": (SUPPLY, SUPPLY_SCHEMA, "server"),
}

# --- O'z-o'zini o'rgatish (learning.py) ----------------------------------------

LESSON = (
    "An AI agent of a design/construction company made a mistake and the user corrected it. "
    "Turn the correction into ONE short, general, reusable instruction for the agent (imperative, "
    "max 25 words, in the user's language), not a retelling of this case. Keep concrete facts the user "
    "insists on (names, categories, defaults). scope=all if it applies to every agent (e.g. tone, "
    "language), else agent. Reply JSON only."
)
LESSON_SCHEMA = {
    "type": "object",
    "properties": {"rule": {"type": "string"}, "scope": {"type": "string", "enum": ["agent", "all"]}},
    "required": ["rule", "scope"],
    "additionalProperties": False,
}

CONSOLIDATE = (
    "Merge an AI agent's learned user rules (newest first) into at most 8 short rules: drop duplicates, "
    "merge overlapping ones, and when two rules conflict keep the NEWER one. Keep the original language. "
    "Reply JSON only."
)
CONSOLIDATE_SCHEMA = {
    "type": "object",
    "properties": {"rules": {"type": "array", "items": {"type": "string"}}},
    "required": ["rules"],
    "additionalProperties": False,
}

# Ishchi kompyuterga ish: qaysi fayllar (tarjima / PDF+shtamp / normokontrol).
WORKER_REQUEST = (
    "Extract which project files the user wants processed. project: name from the list ('' if not said). "
    "object: building/object ('' = all). discipline: code like AR, KJ, OV ('' = all). "
    "file: part of a file name if mentioned ('' otherwise, never use generic Word, DOC, DOCX or DWG as a name). target_lang: zh, ru or en for translation "
    "('' if not a translation or not said). Reply JSON only."
)
WORKER_REQUEST_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"}, "object": {"type": "string"}, "discipline": {"type": "string"},
        "file": {"type": "string"}, "target_lang": {"type": "string", "enum": ["zh", "ru", "en", ""]},
    },
    "required": ["project", "object", "discipline", "file", "target_lang"],
    "additionalProperties": False,
}
