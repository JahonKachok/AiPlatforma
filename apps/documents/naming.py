"""Fayl nomi standarti: «Shifr + bitta probel + Intizom kodi va nomi».

Masalan: ``GTP_MIM_D125_BL01_AR_001 AR Arxitektura yechimlari.dwg``.

Shifr Pult'dagi qoida (CipherRule) bo'yicha yig'iladi — static/pult/pult.js
(cipherBase/areaOf/assignCiphers) bilan bir xil. «Состав проекта»da bo'limga
shifr berilgan bo'lsa, birinchi navbatda o'sha ishlatiladi. Loyihada shifr
qoidasi ham, tayyor shifr ham bo'lmasa — fayl nomi o'zgartirilmaydi: shifrsiz
nom bir bo'limdagi turli hujjatlarni bir-biridan ajratmas edi.
"""
import re

from django.core.files import File

from .models import Document

_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_NOT_DOCS = ("Объект", "Этап", "Веха")


def _clean(value):
    return " ".join(_UNSAFE.sub(" ", str(value or "")).split()).strip(" .")


def _cipher_text(value):
    return _clean(value).replace(" ", "_").upper()


def _wbs_key(row):
    return [int(p) if p.isdigit() else 0 for p in row.wbs.split(".")], row.pk


def _plan_rows(section):
    """(obyekt qatori, shu obyektdagi shu intizom qatorlari) — «Состав проекта»dan."""
    from apps.pult.models import PlanRow
    from apps.pult.plan import canonical_code, discipline_index

    sub = section.sub_object
    if sub is None:
        return None, []
    rows = sorted(PlanRow.objects.filter(project_id=section.project_id), key=_wbs_key)
    objects = [r for r in rows if r.kind == "Объект" and r.wbs]
    names = {sub.name.casefold()} if not sub.parent_id else {f"{sub.parent.name} · {sub.name}".casefold()}
    row = (next((r for r in objects if r.source_key == f"so:{sub.pk}"), None)
           or next((r for r in objects if not r.source_key and r.name.strip().casefold() in names), None))
    if row is None:
        return None, []
    index = discipline_index()
    code = canonical_code(section.discipline.code, index)
    return row, [r for r in rows if r.kind not in _NOT_DOCS and r.wbs.startswith(row.wbs + ".")
                 and r.code and canonical_code(r.code, index) == code]


def _cipher_base(section, object_row):
    from apps.pult.models import CipherRule
    from apps.pult.plan import latin_code

    rule = CipherRule.objects.filter(project_id=section.project_id).first()
    if rule is None:
        return "", 3
    config = getattr(section.discipline, "pult_config", None)
    latin = (config.latin_code if config else "") or latin_code(section.discipline.code)
    area = object_row.code.strip().upper() if object_row else ""
    if area.isdigit():
        area = "BL" + area.zfill(2)
    parts = (rule.prefix, rule.client, rule.code, area or rule.common or "ZZ01", latin)
    return "_".join(filter(None, map(_cipher_text, parts))), max(2, min(8, rule.digits or 3))


def cipher_for(section, document=None):
    """Hujjat shifri; ``document`` berilsa (yangi reviziya) — uning o'z shifri
    saqlanadi. Shifr aniqlanmasa — bo'sh satr. Yangi raqam ajratilganda
    chaqiruvchi tranzaksiya ichida bo'lishi kerak (loyiha qatori qulflanadi)."""
    from apps.projects.models import Project
    from apps.pult.models import PlanRow

    object_row, rows = _plan_rows(section)
    base, digits = _cipher_base(section, object_row)
    planned = [c for c in (_cipher_text(r.doc) for r in rows) if c]
    if not base and not planned:
        return ""
    numbered = re.compile(rf"{re.escape(base)}_(\d+)") if base else None
    if document is not None:
        current = document.original_name.partition(" ")[0]
        if current in planned or (numbered and numbered.fullmatch(current)):
            return current
    Project.objects.select_for_update().get(pk=section.project_id)
    used = {name.partition(" ")[0] for name in
            Document.objects.filter(project_id=section.project_id).values_list("original_name", flat=True)}
    free = next((c for c in planned if c not in used), None)
    if free or not numbered:
        return free or ""
    used |= {_cipher_text(doc) for doc in
             PlanRow.objects.filter(project_id=section.project_id).exclude(doc="").values_list("doc", flat=True)}
    numbers = [int(m[1]) for m in map(numbered.fullmatch, used) if m]
    return f"{base}_{max(numbers, default=0) + 1:0{digits}d}"


def standard_name(cipher, discipline, filename):
    """Standart nom; kengaytma yuklangan fayldan olinadi."""
    ext = filename.rpartition(".")[2].lower() if "." in filename else ""
    code, title = _clean(discipline.code), _clean(discipline.name)
    label = title if title.upper().split(" ")[0] == code.upper() else f"{code} {title}"
    return f"{cipher} {label}"[:200].rstrip(" .") + (f".{ext}" if ext else "")


def standardize(upload, section, document=None):
    """Yuklanayotgan faylga standart nom beradi -> yangi nomli File (yoki shifr
    bo'lmasa/bo'lim tanlanmasa — o'sha faylning o'zi)."""
    cipher = cipher_for(section, document) if section is not None else ""
    if not cipher:
        return upload
    renamed = File(getattr(upload, "file", None) or upload, name=standard_name(cipher, section.discipline, upload.name))
    renamed.content_type = getattr(upload, "content_type", "") or ""
    return renamed
