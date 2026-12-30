"""Buxgalter biriktirilganda ikki alohida tasdiq talab qilinadi."""
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import approval_admins, can_confirm
from apps.pult.services import PultError

from . import journal
from .models import PendingAction, SupplyRequest
from .orchestrator import PENDING_TTL, Reply, _confirm_buttons, _execute, _fmt, t


def _accountant():
    email = settings.GASTEC_ACCOUNTANT_EMAIL.strip()
    if not email:
        return None
    person = approval_admins().filter(email__iexact=email).first()
    if not person or not person.telegram_chat_id:
        raise PultError("Для второго подтверждения укажите активного администратора с Telegram.", 403)
    return person


def queue_review(admin, kind, data, lang, request=None):
    from apps.telegram_bot.services import send_message

    if not can_confirm(admin):
        raise PultError("Подтверждение доступно только администратору.", 403)
    try:
        reviewer = _accountant()
    except PultError as exc:
        transaction.set_rollback(True)
        return Reply(exc.message)
    if not reviewer:
        return None
    if reviewer.pk == admin.pk:
        transaction.set_rollback(True)
        return Reply("Ikkinchi tasdiqni boshqa administrator berishi kerak.")
    cutoff = timezone.now() - PENDING_TTL
    if request and PendingAction.objects.filter(kind="finance_review", done_at=None, created_at__gte=cutoff,
                                                payload__request=request.pk).exists():
        return Reply("Ariza buxgalter tasdig‘ini kutmoqda.")
    payload = {"admin": str(admin.pk), "kind": kind, "data": data, "request": request.pk if request else None}
    review = PendingAction.objects.create(user=reviewer, kind="finance_review", payload=payload)
    lines = [f"Tasdiqladi · {admin.full_name}", f"{data.get('date')} · {_fmt(data['amount'], data['currency'])}",
             data.get("project", ""), data.get("counterparty", ""), data.get("contract", ""),
             data.get("project_category") or data.get("office_category"), data.get("note", "")]
    if kind == "project_operation":
        lines.append(f"{data['direction']} · {data['method']}")
    else:
        lines.append(data.get("period", ""))
    summary = "\n".join(str(x) for x in lines if x)
    if not send_message(reviewer.telegram_chat_id, summary, parse_mode=None, buttons=_confirm_buttons(lang, review)):
        transaction.set_rollback(True)
        return Reply("Buxgalterga xabar yetkazilmadi. Tasdiqlashni takrorlang.")
    journal.record(admin, "treasurer", "finance_submitted", f"{review.pk} · {summary}"[:500])
    return Reply("Buxgalterga tasdiqlash uchun yuborildi.")


@transaction.atomic
def countersign(user, data, lang):
    parts = data.split(":")
    expired = Reply(t("pd.expired", lang))
    if len(parts) != 3 or parts[0] != "ag" or parts[1] not in ("ok", "no"):
        return expired
    try:
        key = UUID(parts[2])
        if not can_confirm(user) or _accountant() != user:
            return expired
    except (ValueError, PultError):
        return expired
    pending = PendingAction.objects.select_for_update().filter(
        pk=key, kind="finance_review", user=user, done_at=None, created_at__gte=timezone.now() - PENDING_TTL,
    ).first()
    if not pending:
        return expired
    approval = pending.payload
    admin = approval_admins().filter(pk=approval["admin"]).first()
    if not admin or admin == user:
        return expired
    pending.done_at = timezone.now()
    pending.save(update_fields=["done_at"])
    if parts[1] == "no":
        journal.record(user, "treasurer", "finance_rejected", str(key))
        return Reply("Buxgalter operatsiyani rad etdi.")
    kind, payload = approval["kind"], approval["data"]
    try:
        if kind == "supply_payment":
            from .supply import post_purchase

            req = SupplyRequest.objects.select_for_update().filter(
                pk=approval["request"], status=SupplyRequest.Status.NEW,
                amount=payload["amount"], currency=payload["currency"],
            ).first()
            if not req:
                return expired
            result = post_purchase(admin, req, payload, lang)
        elif kind in ("project_operation", "office_expense"):
            operation = PendingAction(user=admin, kind=kind, payload=payload)
            name, args = _execute(operation)
            result = Reply(t(f"ag.{name}", lang, **args))
        else:
            return expired
    except PultError as exc:
        transaction.set_rollback(True)
        return Reply(f"⚠️ {exc.message}")
    journal.record(user, "treasurer", "finance_confirmed", str(key))
    return result
