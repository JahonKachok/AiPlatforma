"""Private Telegram requests for task sign-off, separate from term and document approvals."""
from django.conf import settings
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, approval_admins
from apps.tasks.permissions import resolve_reviewer
from apps.telegram_bot.texts import t

from .models import PlanRow, TaskWorkflow, WorkflowStatus as WS
from .services import effective_status, plan_date


def decision_makers(task):
    return approval_admins().exclude(pk=task.assignee_id)


def recipients(task):
    # Keep the assigned GIP informed even when the manager makes the decision.
    ids = decision_makers(task).values("pk")
    target = resolve_reviewer(task) or task.creator
    allowed = Q(pk__in=ids)
    if target.role in (User.Role.GIP, User.Role.GIP_ASSISTANT):
        allowed |= Q(pk=target.pk)
    return User.objects.filter(allowed, is_active=True, telegram_chat_id__isnull=False).exclude(
        telegram_chat_id="").exclude(pk=task.assignee_id)


def pending(workflow_id, token):
    wf = TaskWorkflow.objects.filter(pk=workflow_id, approval_token=token, status=WS.APPROVAL).select_related(
        "task__project", "task__creator", "task__reviewer", "task__assignee",
        "task__section__discipline", "task__section__sub_object", "task__sub_object",
    ).first()
    if wf and effective_status(wf.task, wf) == WS.APPROVAL:
        return wf
    return None


def queue_request(workflow_id, token):
    from .tasks import send_approval_request

    wf = pending(workflow_id, token)
    if not wf:
        return
    for user in recipients(wf.task):
        send_approval_request.delay(wf.pk, token, str(user.pk))


def buttons(wf, lang):
    if not wf.approval_token:
        return []
    suffix = f"{wf.number}:{wf.approval_token.hex}"
    return [[(t("pd.agreed", lang), f"pd:yes:{suffix}"),
             (t("pd.not_agreed", lang), f"pd:no:{suffix}")]]


def _name(user):
    return (user.full_name or user.email) if user else "—"


def _date(value):
    return value.strftime("%d.%m.%Y") if value else "—"


def _url(name, *args):
    return settings.FRONTEND_URL.rstrip("/") + reverse(name, args=args)


def _details(wf, lang):
    task = wf.task
    section = task.section
    section_name = f"{section.discipline.code} · {section.name}" if section else ""
    if wf.section:
        row = PlanRow.objects.filter(project=task.project, pk=wf.section).first()
        if row:
            section_name = " · ".join(filter(None, (row.wbs, row.code, row.name)))
    reviewer = resolve_reviewer(task) or task.creator
    kind = t("pd.at_client" if wf.approver_kind == "Заказчик" else "pd.at_gip", lang)
    yield t("pd.approval_info", lang, n=wf.number, kind=kind, title=task.title,
            project=task.project.name, customer=task.project.client_name or "—",
            obj=task.object_name or "—", section=section_name or "—", flow=wf.flow,
            stage=wf.stage or "—", category=wf.type or "—", dept=wf.dept or "—",
            creator=_name(task.creator), executor=_name(task.assignee), reviewer=_name(reviewer),
            priority=task.get_priority_display(), created=_date(timezone.localdate(task.created_at)),
            start=_date(wf.start_date), due=_date(plan_date(task, wf)), days=wf.days or "—",
            since=_date(wf.approval_since), done=round(wf.done * 100),
            hours=wf.hours if wf.hours is not None else "—",
            amount=f"{wf.amount:,.2f}".replace(",", " ") if wf.amount is not None else "—",
            reworks=wf.reworks, missed=wf.missed_reports,
            source="✅" if wf.source_ok else "—", intermediate="✅" if wf.mid_file_ok else "—",
            subject=wf.approval_subject or "—", description=task.description or "—", tz=wf.tz or "—")
    for attachment in task.attachments.select_related("user").all():
        yield (f"📎 {attachment.filename} · {attachment.file_size:,} B · {_name(attachment.user)}\n"
               + _url("tasks:download_attachment", task.pk, attachment.pk))
    # A submission is stored as both a task comment and a status report.
    # Keep its author and timestamp without sending the full brief three times.
    submission = f"Согласование: {wf.approval_subject}"
    for comment in task.comments.select_related("user").all():
        stamp = timezone.localtime(comment.created_at)
        body = "Согласование" if comment.content == submission else comment.content
        yield f"💬 {stamp:%d.%m.%Y %H:%M} · {_name(comment.user)}\n{body}"
    for report in task.pult_reports.select_related("author").all():
        pct = f" · {report.done:.0%}" if report.done is not None else ""
        author = _name(report.author)
        body = "Согласование" if report.comment == f"▶ {submission} · {author}" else report.comment
        yield f"📊 {_date(report.date)} · {author}{pct}\n{body}"
    yield f"🔗 GASTEC №{wf.number}\n{_url('tasks:detail', task.pk)}"


def messages(wf, user, lang):
    """Keep long briefs intact. Only the final message carries the decision buttons."""
    text = "\n\n".join(_details(wf, lang))
    result = []
    while text:
        # Leave room for supplementary Unicode characters and Telegram's 4096 limit.
        size = 3800 if len(text[:3800].encode("utf-16-le")) <= 8000 else 1950
        end = len(text) if len(text) <= size else text.rfind("\n", 0, size)
        if end <= 0:
            end = size
        result.append((text[:end], []))
        text = text[end:].lstrip("\n")
    if decision_makers(wf.task).filter(pk=user.pk).exists():
        result[-1] = (result[-1][0], buttons(wf, lang))
    return result
