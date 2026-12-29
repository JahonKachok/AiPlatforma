"""Zavxoz zayavkalari: xodim Telegram'da so'raydi -> rahbar tasdiqlaydi ->
moliyada ofis xarajati qatori (ТЗ: «Запрос -> заявка + строка в финансах»).

Tugmalar: ``zr:ok:<№>`` / ``zr:no:<№>``. Summa aytilmagan bo'lsa, rahbar
tasdiqlaganda bot summani so'raydi (wait ``zr_amount``).
"""
import re

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.models import approval_admins, can_confirm
from apps.telegram_bot.texts import t

from . import journal, prompts
from .models import SupplyRequest
from .orchestrator import Reply, _context, _fmt, _memory_rules, save_office_expense
from .services import ask_json


INVENTORY_CATEGORIES = ("furniture", "inventory")


def inventory_text(lang="uz", limit=15):
    from .models import InventoryItem

    items = list(InventoryItem.objects.filter(written_off=False).select_related("responsible")[:limit])
    if not items:
        return ""
    lines = [t("zr.inventory", lang, n=InventoryItem.objects.filter(written_off=False).count())]
    lines.extend(f"• {i.name[:60]} × {i.quantity}" + (f" · {i.responsible.full_name}" if i.responsible else "")
                 for i in items)
    return "\n".join(lines)


def _bosses():
    return approval_admins().exclude(telegram_chat_id__isnull=True).exclude(telegram_chat_id="")


def _lang(user):
    from apps.telegram_bot.services import chat_language

    return chat_language(user.telegram_chat_id) if user.telegram_chat_id else "uz"


def _money(req):
    return _fmt(req.amount, req.currency) if req.amount else "—"


def decision_buttons(req, lang):
    return [[(t("zr.approve", lang), f"zr:ok:{req.number}"), (t("zr.reject", lang), f"zr:no:{req.number}")]]


def request_text(req, lang):
    return t("zr.card", lang, n=req.number, who=req.requested_by.full_name, text=req.text,
             cat=req.category, money=_money(req), date=timezone.localtime(req.created_at).strftime("%d.%m.%Y"))


def request_from_text(user, text, lang="uz", *, history=None):
    """Xodimning erkin so'rovi -> zayavka; rahbarlarga tugmalar bilan yuboriladi."""
    from apps.telegram_bot.services import send_message

    data = ask_json(prompts.SUPPLY + _memory_rules(user, "quartermaster"), _context(user, text, history),
                    prompts.SUPPLY_SCHEMA, agent="quartermaster", max_tokens=400)
    if not data or not data.get("items"):
        data = {"items": text[:500], "category": "other", "amount": 0, "currency": "UZS", "period": "once"}
    with transaction.atomic():
        number = (SupplyRequest.objects.select_for_update().aggregate(m=Max("number"))["m"] or 0) + 1
        req = SupplyRequest.objects.create(
            number=number, requested_by=user, text=data["items"][:500], category=data.get("category") or "other",
            amount=max(0.0, float(data.get("amount") or 0)), currency=data.get("currency") or "UZS",
            period=data.get("period") or "once",
        )
    journal.record(user, "quartermaster", "supply_request", f"🏢 Заявка №{req.number}: {req.text[:150]}")
    urgent = re.search(r"\b(?:срочно|срочная|shoshilinch|zudlik bilan|urgent)\b", text, re.I)
    if not urgent and not can_confirm(user):
        return Reply(t("zr.digest", lang, n=req.number))
    sent = 0
    for boss in _bosses():
        if boss.pk == user.pk:
            continue
        blang = _lang(boss)
        sent += bool(send_message(boss.telegram_chat_id, request_text(req, blang), parse_mode=None,
                                  buttons=decision_buttons(req, blang)))

    if can_confirm(user):  # rahbarning o'zi yozgan bo'lsa — darhol qaror tugmalari
        return Reply(request_text(req, lang), decision_buttons(req, lang))
    return Reply(t("zr.sent", lang, n=req.number) if sent else t("zr.sent_nobody", lang, n=req.number))


def _approve(user, req, lang):
    data = {"office_category": req.category, "amount": req.amount, "currency": req.currency, "period": req.period,
            "counterparty": req.requested_by.full_name, "note": f"Заявка №{req.number}: {req.text[:200]}", "date": ""}
    from .accounting import queue_review

    data["date"] = timezone.localdate().isoformat()
    waiting = queue_review(user, "supply_payment", data, lang, request=req)
    if waiting:
        return waiting
    return post_purchase(user, req, data, lang)


def post_purchase(user, req, data, lang):
    from apps.telegram_bot.services import send_message

    expense, money, _stored = save_office_expense(user, data, request=req)
    req.status, req.decided_by, req.decided_at, req.expense = SupplyRequest.Status.APPROVED, user, timezone.now(), expense
    req.save(update_fields=["status", "decided_by", "decided_at", "expense"])
    if req.category in INVENTORY_CATEGORIES:
        from .models import InventoryItem

        qty = re.match(r"\s*(\d{1,4})", req.text)
        InventoryItem.objects.create(name=req.text[:255], quantity=int(qty[1]) if qty else 1, category=req.category,
                                     responsible=req.requested_by, request=req)
    owner = req.requested_by
    if owner.telegram_chat_id and owner.pk != user.pk:
        send_message(owner.telegram_chat_id, t("zr.approved_owner", _lang(owner), n=req.number, money=money),
                     parse_mode=None)
    return Reply(t("zr.approved", lang, n=req.number, money=money))


def decide(user, data, lang="uz"):
    """zr:ok:<№> / zr:no:<№> — faqat rahbar."""
    from apps.telegram_bot.services import send_message

    match = re.fullmatch(r"zr:(ok|no):(\d{1,9})", data or "")
    if not match or user is None:
        return Reply(t("pd.expired", lang))
    if not can_confirm(user):
        return Reply(t("ag.finance_denied", lang))
    with transaction.atomic():
        req = (SupplyRequest.objects.select_for_update().select_related("requested_by")
               .filter(number=int(match[2]), status=SupplyRequest.Status.NEW).first())
        if req is None:
            return Reply(t("pd.expired", lang))
        if match[1] == "no":
            req.status, req.decided_by, req.decided_at = SupplyRequest.Status.REJECTED, user, timezone.now()
            req.save(update_fields=["status", "decided_by", "decided_at"])
            journal.record(user, "quartermaster", "supply_reject", f"🏢 Заявка №{req.number} отклонена",
                           {"kind": "supply_reject", "request": req.pk})
            owner = req.requested_by
            if owner.telegram_chat_id and owner.pk != user.pk:
                send_message(owner.telegram_chat_id, t("zr.rejected_owner", _lang(owner), n=req.number), parse_mode=None)
            return Reply(t("zr.rejected", lang, n=req.number))
        if not req.amount:
            return Reply(t("zr.ask_amount", lang, n=req.number), wait={"a": "zr_amount", "n": req.number})
        return _approve(user, req, lang)


_MULT = [(re.compile(r"(млрд|milliard|mlrd)", re.I), 1e9), (re.compile(r"(млн|mln|million|миллион)", re.I), 1e6),
         (re.compile(r"(тыс|ming|k\b)", re.I), 1e3)]


def parse_amount(text):
    """«1 250 000», «1.5 млн», «300$» -> (summa, valyuta) yoki (None, None)."""
    match = re.search(r"\d[\d\s]*(?:[.,]\d+)?", text or "")
    if not match:
        return None, None
    value = float(match[0].replace(" ", "").replace(",", "."))
    for rx, mult in _MULT:
        if rx.search(text):
            value *= mult
            break
    currency = "USD" if re.search(r"(\$|usd|dollar|доллар)", text, re.I) else "UZS"
    return (value, currency) if value > 0 else (None, None)


def set_amount(user, number, text, lang="uz"):
    """Rahbar summani yozdi -> zayavka tasdiqlanadi."""

    if user is None or not can_confirm(user):
        return Reply(t("ag.finance_denied", lang))
    amount, currency = parse_amount(text)
    if amount is None:
        return Reply(t("zr.ask_amount", lang, n=number), wait={"a": "zr_amount", "n": number})
    with transaction.atomic():
        req = (SupplyRequest.objects.select_for_update().select_related("requested_by")
               .filter(number=number, status=SupplyRequest.Status.NEW).first())
        if req is None:
            return Reply(t("pd.expired", lang))
        req.amount, req.currency = amount, currency
        req.save(update_fields=["amount", "currency"])
        return _approve(user, req, lang)


def open_requests(user, lang="uz"):
    """Rahbar: kutayotgan zayavkalar (tugmalar bilan); xodim: o'zining oxirgilari."""
    from apps.pult.services import is_boss

    if is_boss(user):
        rows = list(SupplyRequest.objects.filter(status=SupplyRequest.Status.NEW).select_related("requested_by")[:10])
        return [Reply(request_text(r, lang), decision_buttons(r, lang) if can_confirm(user) else []) for r in rows]
    rows = list(SupplyRequest.objects.filter(requested_by=user).select_related("requested_by")[:10])
    labels = dict(SupplyRequest.Status.choices)
    return [Reply("\n".join(f"№{r.number} · {labels[r.status]} · {r.text[:80]} · {_money(r)}" for r in rows))] if rows else []


def daily_digest():
    from .reviews import deliver

    day = timezone.localdate()
    rows = SupplyRequest.objects.filter(status=SupplyRequest.Status.NEW).select_related("requested_by").order_by("number")
    lines = [f"№{r.number} · {r.requested_by.full_name} · {r.text[:150]} · {_money(r)}" for r in rows]
    if not lines:
        return 0
    lines.append("Telegram · /zavxoz")
    return sum(deliver(user, "quartermaster", "daily_requests", day, "Xaridlar · tasdiq kutilmoqda", lines)
               for user in approval_admins())
