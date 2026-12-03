"""«Финансы GASTEC 2026» Google-jadvali bilan aloqa (ТЗ: «хранение — Google-таблицы,
которые руководитель и так ведёт»; «колонки с формулами агенты не трогают»).

- Har bir yangi operatsiya «Операции» varag'iga qator bo'lib qo'shiladi. Faqat
  FINANCE_SHEET_COLUMNS da ko'rsatilgan ustunlarga qiymat yoziladi; qolgan
  ustunlar (formulalar) yangi qatorda bo'sh qoladi, eski qatorlarga tegilmaydi.
- Takror yozilmaydi: har operatsiya uchun «GASTEC_OP_<№>» nomli diapazon belgisi.
- Otkat: «№» ustunida qator topiladi, «status» (yoki «note») ustuniga «ОТМЕНЕНО».
- «Люди» varag'idagi ismlar Kaznachey uchun odamlar ro'yxatiga qo'shiladi.
Jadval sozlanmagan bo'lsa (FINANCE_SHEET_ID bo'sh) — hech narsa qilinmaydi.
"""
import json
import logging
import time
from urllib.parse import quote

import requests

from apps.core.runtime_config import get_config

logger = logging.getLogger(__name__)

DEFAULT_COLUMNS = {
    "number": "№", "date": "Дата", "project": "Проект", "who": "Кто", "cat": "Категория",
    "method": "Способ", "uzs": "Сумма, сум", "usd": "Сумма, $", "note": "Примечание",
}
CANCELLED = "ОТМЕНЕНО"
PEOPLE_TTL = 600
_people_cache = (0.0, "", [])


def is_configured():
    from apps.documents import drive

    return bool(get_config("FINANCE_SHEET_ID")) and drive.is_configured()


def _columns():
    raw = get_config("FINANCE_SHEET_COLUMNS")
    if not raw:
        return DEFAULT_COLUMNS
    data = json.loads(raw)
    if not isinstance(data, dict) or "number" not in data:
        raise ValueError("FINANCE_SHEET_COLUMNS: JSON with at least the \"number\" column")
    return data


def _tab(key, default):
    return get_config(key) or default


def _url():
    return "https://sheets.googleapis.com/v4/spreadsheets/" + quote(get_config("FINANCE_SHEET_ID"), safe="")


def _range(tab, cells):
    return quote("'" + tab.replace("'", "''") + "'!" + cells, safe="")


def _header_row():
    try:
        return max(1, int(get_config("FINANCE_SHEET_HEADER_ROW") or 1))
    except ValueError:
        return 1


def _session():
    from apps.documents import drive

    return drive._session()


def _headers(session, tab):
    row = _header_row()
    response = session.get(_url() + "/values/" + _range(tab, f"{row}:{row}"), timeout=30)
    response.raise_for_status()
    rows = response.json().get("values", [])
    return rows[0] if rows else []


def row_values(info):
    """OperationInfo -> {maydon: qiymat} (jadval uchun)."""
    r = info.record
    signed = r.signed_amount
    return {
        "number": info.number, "date": r.date.strftime("%d.%m.%Y"), "project": r.project.name,
        "who": info.counterparty, "cat": info.category, "method": info.method,
        "uzs": signed if r.currency == "UZS" else "", "usd": signed if r.currency == "USD" else "",
        "note": r.description or "", "contract": info.contract.code if info.contract_id else "",
        "status": CANCELLED if r.status == "cancelled" else "",
    }


def _cell(value):
    if value in ("", None):
        return {}
    if isinstance(value, (int, float)):
        return {"userEnteredValue": {"numberValue": value}}
    return {"userEnteredValue": {"stringValue": str(value)}}


def row_cells(headers, columns, values):
    cells = [{} for _ in headers]
    for field, title in columns.items():
        if field not in values:
            raise ValueError(f"Unknown finance column field: {field}")
        if headers.count(title) != 1:
            raise ValueError(f"Missing or ambiguous header in the finance sheet: {title}")
        cells[headers.index(title)] = _cell(values[field])
    return cells


def append_operations(numbers):
    """Operatsiyalarni «Операции» varag'iga qo'shadi (takror qo'shmaydi)."""
    from .models import OperationInfo

    if not is_configured() or not numbers:
        return 0
    tab = _tab("FINANCE_SHEET_OPS_TAB", "Операции")
    session = _session()
    meta = session.get(_url(), params={"fields": "sheets(properties(sheetId,title)),namedRanges(name)"}, timeout=30)
    meta.raise_for_status()
    metadata = meta.json()
    sheet = next((s["properties"] for s in metadata["sheets"] if s["properties"]["title"] == tab), None)
    if sheet is None:
        raise ValueError(f"Sheet tab not found: {tab}")
    done = {r["name"] for r in metadata.get("namedRanges", [])}
    headers, columns = _headers(session, tab), _columns()
    row = _header_row()
    marker_range = {"sheetId": sheet["sheetId"], "startRowIndex": row - 1, "endRowIndex": row,
                    "startColumnIndex": 0, "endColumnIndex": 1}
    batch, rows = [], []
    for info in OperationInfo.objects.filter(number__in=numbers).select_related("record", "record__project", "contract"):
        marker = f"GASTEC_OP_{info.number}"
        if marker in done:
            continue
        batch.append({"addNamedRange": {"namedRange": {"name": marker, "range": marker_range}}})
        rows.append({"values": row_cells(headers, columns, row_values(info))})
    if not rows:
        return 0
    batch.append({"appendCells": {"sheetId": sheet["sheetId"], "rows": rows, "fields": "userEnteredValue"}})
    session.post(_url() + ":batchUpdate", json={"requests": batch}, timeout=30).raise_for_status()
    return len(rows)


def _column_letter(index):
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def mark_cancelled(numbers):
    """Otkat: jadvaldagi qatorlarga «ОТМЕНЕНО» yoziladi (qator o'chirilmaydi)."""
    if not is_configured() or not numbers:
        return 0
    tab = _tab("FINANCE_SHEET_OPS_TAB", "Операции")
    session, columns = _session(), _columns()
    headers = _headers(session, tab)
    target = columns.get("status") or columns.get("note")
    if not target or headers.count(target) != 1 or headers.count(columns["number"]) != 1:
        raise ValueError("Finance sheet: map a \"status\" or \"note\" column to mark cancellations")
    num_col = _column_letter(headers.index(columns["number"]))
    response = session.get(_url() + "/values/" + _range(tab, f"{num_col}:{num_col}"), timeout=30)
    response.raise_for_status()
    wanted = {str(n) for n in numbers}
    col = _column_letter(headers.index(target))
    data = []
    for i, cell in enumerate(response.json().get("values", []), 1):
        if i > _header_row() and cell and str(cell[0]).strip() in wanted:
            data.append({"range": "'" + tab.replace("'", "''") + f"'!{col}{i}", "values": [[CANCELLED]]})
    if data:
        session.post(_url() + "/values:batchUpdate", json={"valueInputOption": "RAW", "data": data},
                     timeout=30).raise_for_status()
    return len(data)


def people():
    """«Люди» varag'idagi ismlar (birinchi ustun), 10 daqiqa keshlanadi. Xato bo'lsa []."""
    global _people_cache
    if not is_configured():
        return []
    book = get_config("FINANCE_SHEET_ID")
    at, cached_book, names = _people_cache
    if cached_book == book and time.monotonic() - at < PEOPLE_TTL:
        return names
    tab = _tab("FINANCE_SHEET_PEOPLE_TAB", "Люди")
    try:
        response = _session().get(_url() + "/values/" + _range(tab, "A:A"), timeout=15)
        response.raise_for_status()
        rows = response.json().get("values", [])
    except Exception as exc:  # jadval vaqtincha ishlamasa — Kaznachey baza bo'yicha ishlayveradi
        logger.warning("«Люди» varag'ini o'qib bo'lmadi: %s", exc)
        return names if cached_book == book else []
    names = [str(r[0]).strip() for r in rows[_header_row():] if r and str(r[0]).strip()]
    _people_cache = (time.monotonic(), book, names)
    return names


def error_text(exc):
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"Google Sheets HTTP {exc.response.status_code}"
    return str(exc)[:300]
