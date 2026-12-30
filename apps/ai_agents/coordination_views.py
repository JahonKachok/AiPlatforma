import logging
import uuid
from pathlib import Path

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import can_confirm
from apps.core.permissions import role_required
from apps.documents.services import file_basename
from apps.worker.services import accepts, online_kinds

from . import briefs, coordinator, journal, services, supervision
from .models import AgentAssignment
from .monitoring import AGENT_NAMES

logger = logging.getLogger(__name__)


class BatchForm(forms.Form):
    batch = forms.UUIDField(widget=forms.HiddenInput)
    brief = forms.CharField(max_length=12000, widget=forms.Textarea(attrs={
        "class": "field-input", "rows": 4,
        "placeholder": "Xodimlar yuklamasini ko‘rsat\nKPI reytingini hisobla\nSmeta faylini tarjima qil",
    }))
    use_ai = forms.BooleanField(required=False)
    drawing = forms.ModelChoiceField(queryset=None, required=False, empty_label="Faylsiz bajarish",
                                     widget=forms.Select(attrs={"class": "field-input"}))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["drawing"].queryset = coordinator.documents(user).filter(
            versions__isnull=False, file__iregex=r"\.(pdf|dwg|docx?)$"
        ).distinct()
        self.fields["drawing"].label_from_instance = lambda doc: f"{doc.project.name} · {file_basename(doc)}"


@role_required("admin", "manager")
def board(request):
    allowed = can_confirm(request.user)
    if request.method == "POST" and not allowed:
        raise PermissionDenied
    mine = AgentAssignment.objects.filter(owner=request.user)
    results = []
    initial = {"batch": uuid.uuid4()}
    word_only = request.method == "GET" and request.GET.get("word") == "1"
    if word_only:
        initial["brief"] = "Word faylini PDFga o‘tkaz."
    elif allowed and request.method == "GET" and request.GET.get("example") == "1":
        initial["brief"] = Path(__file__).with_name("example_uz.txt").read_text(encoding="utf-8")
        results = coordinator.run_batch(request.user, initial["batch"], coordinator.plan(initial["brief"]))
    form = BatchForm(request.POST if request.method == "POST" else None, user=request.user, initial=initial)
    if word_only:
        field = form.fields["drawing"]
        field.queryset = field.queryset.filter(file__iregex=r"\.docx?$")
        field.empty_label = "Word faylini tanlang (.doc, .docx)"
    preview = False
    if request.method == "POST" and (form.is_valid() or set(form.errors) == {"drawing"}):
        data = form.cleaned_data
        try:
            use_ai = data["use_ai"] and not briefs.restricted(data["brief"])
            if use_ai and services.rate_limited(request.user):
                raise ValueError("AI so‘rovlari chegarasiga yetdingiz. Keyinroq urinib ko‘ring.")
            brief, project, due_at = coordinator.parse_brief(request.user, data["brief"])
            items = coordinator.plan(brief, use_ai)
            mode = request.POST.get("mode")
            transient = coordinator.preview_only(brief, items)
            if mode == "assign" and transient:
                preview = True
                results = [{"brief": text, "key": key} for text, key in items]
            elif mode == "run" or transient:
                drawing = data.get("drawing") if mode == "run" else None
                results = coordinator.run_batch(request.user, data["batch"], items, drawing, use_ai,
                                                project=project, due_at=due_at)
            else:
                cards = coordinator.assign(request.user, data["batch"], items, project=project, due_at=due_at)
                new = [item for item, created in cards if created]
                duplicates = sorted({item.pk for item, created in cards if not created})
                if new:
                    assigned = sum(bool(item.agent) for item in new)
                    messages.success(request, f"{assigned} ta topshiriq taqsimlandi. Aniqlashtirish kerak: {len(new)-assigned}.")
                if duplicates:
                    messages.info(request, "Mavjud kartochkalar · " + ", ".join(f"#{pk}" for pk in duplicates))
                return redirect("ai_agents:coordinator")
        except ValueError as exc:
            form.add_error("brief", str(exc))
    available = online_kinds()
    for row in results:
        if row.get("job"):
            row["online"] = row["job"].kind in available
        row["label"] = AGENT_NAMES.get(row["key"], "Koordinator · Rahbar hisoboti" if row["key"] else "Agent aniqlanmadi")
    agent = request.GET.get("agent", "")
    if agent in AGENT_NAMES:
        mine = mine.filter(agent=agent)
    elif agent == "unknown":
        mine = mine.filter(agent="")
    now = timezone.now()
    mine = supervision.tracked(mine, now)
    counts = supervision.counts(mine)
    overdue_count = mine.filter(overdue=True).count()
    state = request.GET.get("state", "")
    if state == "overdue":
        mine = mine.filter(overdue=True)
    elif state in supervision.STATES:
        mine = mine.filter(state=state)
    else:
        state = ""
    card = request.GET.get("card", "")
    if card.isascii() and card.isdecimal() and len(card) <= 18:
        mine = mine.filter(pk=int(card))
    page = Paginator(mine.select_related("job", "project"), 15).get_page(request.GET.get("page"))
    docs = coordinator.documents(request.user).exclude(file="").filter(versions__isnull=False).distinct()
    for item in page:
        item.label = AGENT_NAMES.get(item.agent, "Agent tanlang")
        item.accept_by = item.assigned_at + supervision.ACCEPT_WITHIN
        item.action = coordinator.ACTIONS.get(item.agent)
        item.busy = coordinator.busy(item) and not item.finished_at
        if allowed and not item.finished_at and item.agent in coordinator.FILE_AGENTS:
            kinds = coordinator.file_kinds(item.agent, item.brief)
            item.online = bool(available.intersection(kinds))
            item.documents = [doc for doc in docs if (not item.project_id or doc.project_id == item.project_id) and any(
                accepts(kind, file_basename(doc)) for kind in kinds)]
    return render(request, "ai_agents/coordinator.html", {
        "form": form, "results": results, "preview": preview, "page": page, "agents": AGENT_NAMES, "selected": agent,
        "ai_ready": services.is_configured(),
        "director_ready": supervision.report_recipients().exists(), "schedules": supervision.schedule_status(now),
        "state": state, "states": [(k, label, counts.get(k, 0)) for k, label in supervision.STATES.items()],
        "card": card, "overdue_count": overdue_count, "can_confirm": allowed,
    })


@role_required("admin", "manager")
@require_POST
def update(request, pk):
    item = get_object_or_404(AgentAssignment, owner=request.user, pk=pk)
    action = request.POST.get("action")
    if not can_confirm(request.user):
        raise PermissionDenied
    try:
        if action == "deadline":
            due_at = coordinator.parse_deadline(request.POST.get("deadline", ""))
            with transaction.atomic():
                pending = supervision.tracked(AgentAssignment.objects.filter(
                    pk=pk, owner=request.user, due_at=item.due_at
                ), timezone.now()).exclude(state="done")
                if not pending.update(due_at=due_at):
                    raise ValueError("Kartochka o‘zgardi yoki yakunlandi. Sahifani yangilang.")
                journal.record(request.user, item.agent or "coordinator", "deadline",
                               f"#{pk} · {timezone.localtime(due_at):%d.%m.%Y %H:%M}")
            messages.success(request, f"#{pk} · Bajarish muddati tasdiqlandi.")
        elif action == "assign":
            key = request.POST.get("agent")
            if key not in AGENT_NAMES:
                raise ValueError("Agentni tanlang.")
            if key == item.agent:
                raise ValueError("Bu agent allaqachon biriktirilgan.")
            if coordinator.busy(item) or not AgentAssignment.objects.filter(
                pk=pk, finished_at=None, started_at=item.started_at, agent=item.agent, assigned_at=item.assigned_at
            ).update(agent=key, started_at=None, assigned_at=timezone.now(), reminded_at=None):
                raise ValueError("Topshiriqni qayta taqsimlab bo‘lmaydi.")
            journal.record(request.user, key, "reassigned", f"#{pk} · {item.brief}")
        elif action == "run" and item.agent == request.POST.get("agent"):
            if item.agent == "secretary" and services.rate_limited(request.user):
                raise ValueError("AI so‘rovlari chegarasiga yetdingiz.")
            coordinator.execute(item, request.POST)
        else:
            raise ValueError("Topshiriq o‘zgardi. Ijrochini tekshiring.")
    except ValidationError:
        messages.error(request, "Hujjatni ro‘yxatdan tanlang.")
    except ValueError as exc:
        messages.error(request, str(exc))
    except Exception:
        logger.exception("Agent assignment %s failed", pk)
        messages.error(request, "Agent ishni yakunlay olmadi. Qayta urinib ko‘ring.")
    return redirect("ai_agents:coordinator")
