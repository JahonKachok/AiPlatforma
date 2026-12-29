"""Agent jurnali va orqaga qaytarish (ТЗ: «каждое действие агента — строка
«кто, что, когда»; любую запись можно откатить»).

Agent yozuv qilganda ``record()`` chaqiriladi. ``undo`` lug'ati ``kind`` va
shu turdagi ishlovchi uchun kerakli identifikatorlarni saqlaydi. Telegram'da
/journal ro'yxati va «↩️» tugmasi (``jr:u:<id>`` -> ``jr:y:<id>`` tasdiq)
shu modul orqali ishlaydi; sayt admin panelida ham «Orqaga qaytarish» amali bor.
"""
import logging
import re
from html import escape

from django.db import transaction
from django.utils import timezone

from apps.telegram_bot.texts import t

from .models import AgentAction

logger = logging.getLogger(__name__)

JOURNAL_SIZE = 12


class UndoError(Exception):
    pass


def record(user, agent, action, summary, undo=None):
    """Jurnalga qator yozadi. Xato bo'lsa asosiy amal to'xtamaydi."""
    try:
        return AgentAction.objects.create(user=user, agent=agent, action=action, summary=str(summary)[:500],
                                          undo=undo or {})
    except Exception:
        logger.exception("Agent jurnaliga yozib bo'lmadi")
        return None


def _is_boss(user):
    from apps.pult.services import is_boss

    return user is not None and is_boss(user)


def can_undo(user, entry):
    if not entry.can_undo or user is None:
        return False
    from apps.accounts.models import can_confirm
    if entry.agent in ("dispatcher", "kpi", "treasurer", "quartermaster") and entry.undo.get("kind") != "memory":
        return can_confirm(user)
    return _is_boss(user) or entry.user_id == user.pk


# ---------------------------------------------------------------- ishlovchilar

def _undo_operation(data, user):
    from apps.finance.models import FinancialRecord, RecordStatus
    from apps.pult.finance import sync_employee_contract
    from apps.pult.models import Contract

    records = FinancialRecord.objects.filter(pk__in=data.get("records", [])).select_related("pult_info")
    contracts = {r.pult_info.contract_id for r in records if getattr(r, "pult_info", None) and r.pult_info.contract_id}
    numbers = [r.pult_info.number for r in records if getattr(r, "pult_info", None)]
    changed = records.exclude(status=RecordStatus.CANCELLED).update(status=RecordStatus.CANCELLED)
    for contract in Contract.objects.filter(pk__in=contracts):
        sync_employee_contract(contract)
    from apps.pult import sheets

    if numbers and sheets.is_configured():
        from apps.pult.tasks import cancel_in_finance_sheet

        transaction.on_commit(lambda: cancel_in_finance_sheet.delay(numbers))
    return changed


def _undo_expense(data, user):
    from apps.finance.models import AdministrativeExpense

    from .models import SupplyRequest

    deleted = AdministrativeExpense.objects.filter(pk=data.get("expense")).delete()[0]
    if data.get("request"):
        from .models import InventoryItem

        InventoryItem.objects.filter(request_id=data["request"]).delete()
        SupplyRequest.objects.filter(pk=data["request"]).update(
            status=SupplyRequest.Status.NEW, expense=None, decided_by=None, decided_at=None)
    return deleted


def _undo_task_create(data, user):
    from apps.pult.models import ProgressReport
    from apps.pult.models import WorkflowStatus as WS
    from apps.tasks.models import Task

    task = Task.objects.filter(pk=data.get("task")).select_related("workflow").first()
    if task is None:
        return 0
    wf = getattr(task, "workflow", None)
    if (wf is not None and wf.status not in (WS.NEW, WS.DRAFT)) or ProgressReport.objects.filter(task=task).exclude(comment__startswith="▶").exists():
        raise UndoError("task_started")
    task.delete()
    return 1


def _undo_task_status(data, user):
    from apps.pult.models import TaskWorkflow
    from apps.pult.services import log_status, save_workflow

    wf = TaskWorkflow.objects.select_for_update().select_related("task").filter(pk=data.get("wf")).first()
    if wf is None:
        return 0
    before = data.get("before") or {}
    for name in ("status", "reworks", "done"):
        if name in before:
            setattr(wf, name, before[name])
    wf.finished_at = before.get("finished_at") or None
    save_workflow(wf.task, wf)
    log_status(wf.task, wf, user, f"Откат действия агента: {wf.status}")
    return 1


def _undo_jobs(data, user):
    from apps.worker.models import JobStatus, WorkerJob

    return WorkerJob.objects.filter(pk__in=data.get("jobs", []), status=JobStatus.QUEUED).delete()[0]


def _undo_kpi(data, user):
    from .models import KpiPublication

    return KpiPublication.objects.filter(pk=data.get("publication")).delete()[0]


def _undo_memory(data, user):
    from .models import AgentMemory

    return AgentMemory.objects.filter(pk=data.get("memory")).delete()[0]


def _undo_supply_reject(data, user):
    from .models import SupplyRequest

    return SupplyRequest.objects.filter(pk=data.get("request"), status=SupplyRequest.Status.REJECTED).update(
        status=SupplyRequest.Status.NEW, decided_by=None, decided_at=None)


HANDLERS = {
    "operation": _undo_operation,
    "expense": _undo_expense,
    "task_create": _undo_task_create,
    "task_status": _undo_task_status,
    "jobs": _undo_jobs,
    "kpi": _undo_kpi,
    "memory": _undo_memory,
    "supply_reject": _undo_supply_reject,
}


def undo(user, entry_id):
    """Yozuvni orqaga qaytaradi. Natija: kalit ("jr.undone" yoki xato kaliti)."""
    with transaction.atomic():
        entry = AgentAction.objects.select_for_update().filter(pk=entry_id).first()
        if entry is None or not entry.can_undo:
            return "pd.expired"
        if not can_undo(user, entry):
            return "jr.denied"
        handler = HANDLERS.get(entry.undo.get("kind"))
        if handler is None:
            return "jr.not_undoable"
        try:
            handler(entry.undo, user)
        except UndoError as exc:
            transaction.set_rollback(True)
            return f"jr.{exc.args[0]}"
        entry.undone_at, entry.undone_by = timezone.now(), user
        entry.save(update_fields=["undone_at", "undone_by"])
    record(user, "journal", "undo", f"↩️ {entry.summary}")
    return "jr.undone"


# ---------------------------------------------------------------- Telegram

def journal_view(user, lang="uz"):
    """/journal -> (matn HTML, tugmalar). Rahbar hammasini, xodim o'zinikini ko'radi."""
    qs = AgentAction.objects.select_related("user").exclude(action="undo")
    if not _is_boss(user):
        qs = qs.filter(user=user)
    rows = list(qs[:JOURNAL_SIZE])
    if not rows:
        return t("jr.empty", lang), []
    lines, buttons = [t("jr.title", lang)], []
    for i, entry in enumerate(rows, 1):
        local = timezone.localtime(entry.created_at)
        who = escape(entry.user.full_name if entry.user else "—", quote=False)
        mark = " (↩️)" if entry.undone_at else ""
        lines.append(f"{i}. <code>{local:%d.%m %H:%M}</code> {who} · {escape(entry.summary, quote=False)}{mark}")
        if can_undo(user, entry):
            buttons.append((f"↩️ {i}", f"jr:u:{entry.pk}"))
    return "\n".join(lines), [buttons[i:i + 4] for i in range(0, len(buttons), 4)]


def handle_callback(user, data, lang="uz"):
    """jr:u:<id> — tasdiq so'rash; jr:y:<id> — orqaga qaytarish. -> (matn, tugmalar)."""
    if data == "jr:n":
        return t("ag.cancelled", lang), []
    match = re.fullmatch(r"jr:([uy]):([0-9a-f-]{36})", data or "")
    if not match or user is None:
        return t("pd.expired", lang), []
    entry = AgentAction.objects.filter(pk=match[2]).first()
    if entry is None or not can_undo(user, entry):
        return t("jr.denied" if entry and entry.can_undo else "pd.expired", lang), []
    if match[1] == "u":
        return (t("jr.ask", lang, summary=entry.summary),
                [[(t("jr.yes", lang), f"jr:y:{entry.pk}"), (t("ag.cancel", lang), "jr:n")]])
    return t(undo(user, entry.pk), lang, summary=entry.summary), []
