import calendar
from django.db.models import Q
from datetime import date, timedelta

from django.contrib import messages
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.core.json_utils import script_json
from apps.documents.models import AuditLog
from apps.notifications.services import notify_user
from apps.projects.models import Section, SubObject
from apps.projects.permissions import ensure_project_member, visible_projects_for

from .forms import TaskAttachmentForm, TaskCommentForm, TaskForm
from .models import Task, TaskAttachment, TaskComment
from .permissions import (
    can_change_task_status, can_manage_task, is_privileged, resolve_reviewer,
    reviewer_candidates,
)
from .pult_card import STATUS_LABELS, task_card
from .services import submit_task_for_approval


def _visible_tasks(user):
    return Task.objects.filter(project__in=visible_projects_for(user)).select_related(
        "project", "assignee", "creator", "section", "section__sub_object", "sub_object"
    )


def _task_form_cascade_json(user):
    """JSON data the task form's JS uses to cascade Project -> Object -> Pod
    object -> Section, and to narrow the Assignee list down to employees who
    actually have the selected section's discipline (e.g. only architects once
    an AR section is picked)."""
    projects = visible_projects_for(user)
    sub_objects = [
        {"id": str(so.pk), "project_id": str(so.project_id), "parent_id": str(so.parent_id) if so.parent_id else None,
         "name": so.name}
        for so in SubObject.objects.filter(project__in=projects)
    ]
    sections = [
        {"id": str(s.pk), "project_id": str(s.project_id),
         "sub_object_id": str(s.sub_object_id) if s.sub_object_id else None,
         "discipline_id": str(s.discipline_id)}
        for s in Section.objects.filter(project__in=projects).select_related("discipline")
    ]
    discipline_users = {}
    for user_obj in User.objects.filter(is_active=True).prefetch_related("disciplines"):
        for discipline in user_obj.disciplines.all():
            discipline_users.setdefault(str(discipline.id), []).append(
                {"id": str(user_obj.id), "name": user_obj.full_name or user_obj.email}
            )
    from apps.pult.plan import composition_members

    # Ijrochi faqat loyiha tarkibiga biriktirilganlardan tanlanadi
    members = {pid: sorted(ids) for pid, ids in composition_members(projects).items()}
    return script_json({
        "subObjects": sub_objects, "sections": sections, "disciplineUsers": discipline_users,
        "projectMembers": members,
    })


# «Задачи» doskasi: Pult «Канбан разделов» shu yerga qo'shildi. Ustunlar Pult
# holati va bo'lim bosqichidan olinadi (apps.pult.services.board_column).
BOARD_LABELS = {
    "draft": pgettext_lazy("board column", "Draft"), "new": pgettext_lazy("board column", "New"),
    "work": pgettext_lazy("board column", "In progress"), "appr": pgettext_lazy("board column", "Approval"),
    "smeta": pgettext_lazy("board column", "Estimate"), "form": pgettext_lazy("board column", "Formatting"),
    "print": pgettext_lazy("board column", "Printing"), "closed": pgettext_lazy("board column", "Closed"),
}
BOARD_HINTS = {
    "draft": _("From the project composition, waiting for the brief"),
    "new": _("Brief issued, the assignee accepts it"),
    "work": _("Design, questions and rework"),
    "appr": _("With the chief engineer or the client"),
    "smeta": _("Estimate stage"),
    "form": _("Drawing formatting"),
    "print": _("Printing and handover"),
    "closed": _("Accepted in the last 30 days"),
}
NS_COLUMNS = ("new", "work", "closed")
NS_FOLD = {"draft": "new", "appr": "work", "smeta": "work", "form": "work", "print": "work"}
TASK_KINDS = (("", pgettext_lazy("task kind", "All")), ("project", pgettext_lazy("task kind", "Project")),
              ("other", pgettext_lazy("task kind", "Non-standard")))
TASK_VIEWS = (("kanban", _("Kanban")), ("list", _("List")), ("calendar", _("Calendar")))
# Ustun ichidagi oraliq holatlar kartochkada alohida yoziladi
SUBSTATUS = {
    "Есть вопрос": _("Has a question"), "На проверке": _("Under review"),
    "На доработке": _("Needs revision"), "На согласовании": _("Deadline proposed"),
}
CLOSED_DAYS = 30


def _board_rows(tasks):
    """(task, wf, holat, ustun) — har bir vazifa uchun bir marta hisoblanadi."""
    from apps.pult.models import TaskWorkflow
    from apps.pult.services import board_column, effective_status, ensure_workflow

    rows = []
    for task in tasks.select_related("workflow"):
        try:
            wf = task.workflow
        except TaskWorkflow.DoesNotExist:  # signal'dan oldingi eski vazifa
            wf = ensure_workflow(task)
        status = effective_status(task, wf)
        rows.append((task, wf, status, board_column(status, wf.stage)))
    return rows


def _section_codes(rows):
    from apps.pult.models import PlanRow

    ids = {wf.section for _t, wf, _s, _c in rows if wf.section}
    return dict(PlanRow.objects.filter(pk__in=ids).values_list("pk", "code")) if ids else {}


@login_required
def task_board(request):
    from apps.pult.models import Flow
    from apps.pult.services import can_move

    tasks = _visible_tasks(request.user)

    project_id = request.GET.get("project")
    if project_id:
        tasks = tasks.filter(project_id=project_id)
    object_id = request.GET.get("object")
    if object_id:
        tasks = tasks.filter(Q(section__sub_object_id=object_id) | Q(section=None, sub_object_id=object_id))
    subobject_id = request.GET.get("subobject")
    if subobject_id:
        tasks = tasks.filter(section_id=subobject_id)
    assignee_id = request.GET.get("assignee")
    if assignee_id:
        tasks = tasks.filter(assignee_id=assignee_id)
    search = request.GET.get("search")
    if search:
        tasks = tasks.filter(title__icontains=search)
    # «Проектные» — Состав bo'limlariga bog'langan, «Нестандартные» — qolgan hammasi
    kind = request.GET.get("kind", "")
    if kind == "project":
        tasks = tasks.filter(workflow__flow=Flow.PROJECT)
    elif kind == "other":
        tasks = tasks.exclude(workflow__flow=Flow.PROJECT)
    else:
        kind = ""

    all_objects = SubObject.objects.filter(project__in=visible_projects_for(request.user)).select_related("project")
    objects_qs = all_objects
    subobjects_qs = Section.objects.none()
    if project_id:
        objects_qs = all_objects.filter(project_id=project_id)
        subobjects_qs = Section.objects.filter(project_id=project_id, project__in=visible_projects_for(request.user))
        if object_id:
            subobjects_qs = subobjects_qs.filter(sub_object_id=object_id)

    view = request.GET.get("view", "kanban")
    all_tasks = _visible_tasks(request.user)
    stat_cards = [
        {"label": _("Total"), "value": all_tasks.count()},
        {"label": _("In progress"), "value": all_tasks.filter(status=Task.Status.IN_PROGRESS).count(),
         "color": "text-blue-600 dark:text-blue-400"},
        {"label": _("Completed"), "value": all_tasks.filter(status=Task.Status.COMPLETED).count(),
         "color": "text-green-600 dark:text-green-400"},
        {"label": _("Overdue"), "value": all_tasks.filter(
            deadline__lt=date.today()).exclude(status=Task.Status.COMPLETED).count(),
         "color": "text-red-600 dark:text-red-400"},
    ]
    context = {
        "view": view,
        "kind": kind,
        "kinds": TASK_KINDS,
        "view_choices": TASK_VIEWS,
        "project_id": project_id or "",
        "object_id": object_id or "",
        "subobject_id": subobject_id or "",
        "assignee_id": assignee_id or "",
        "search": search or "",
        "projects": visible_projects_for(request.user),
        "objects": objects_qs, "all_objects": all_objects,
        "subobjects": subobjects_qs,
        "assignees": User.objects.filter(is_active=True),
        "stat_cards": stat_cards,
    }

    if view == "list":
        rows = _board_rows(tasks)
        codes = _section_codes(rows)
        context["rows"] = [
            {"task": t, "number": wf.number, "column": BOARD_LABELS.get(col, status),
             "code": codes.get(wf.section, ""), "project_kind": wf.flow == Flow.PROJECT}
            for t, wf, status, col in rows
        ]
    elif view == "calendar":
        year = int(request.GET.get("year", date.today().year))
        month = int(request.GET.get("month", date.today().month))
        cal = calendar.Calendar(firstweekday=0)
        month_days = list(cal.itermonthdates(year, month))
        tasks_by_day = {}
        for task in tasks.filter(deadline__year=year, deadline__month=month):
            tasks_by_day.setdefault(task.deadline, []).append(task)
        prev_month_date = date(year, month, 1) - timedelta(days=1)
        next_month_date = date(year, month, 28) + timedelta(days=7)
        context.update({
            "month_days": month_days,
            "tasks_by_day": tasks_by_day,
            "current_month": date(year, month, 1),
            "prev_year": prev_month_date.year, "prev_month": prev_month_date.month,
            "next_year": next_month_date.year, "next_month": next_month_date.month,
            "today": date.today(),
        })
    else:
        rows = _board_rows(tasks)
        codes = _section_codes(rows)
        visible_ids = set(visible_projects_for(request.user).values_list("pk", flat=True))
        since = date.today() - timedelta(days=CLOSED_DAYS)
        # Nostandart vazifalarda loyiha bosqichlari (qoralama, smeta, oformleniye, pechat) yo'q —
        # faqat «Новая», «В работе», «Закрыто»; oraliq holatlar yaqin ustunga qo'shiladi.
        keys = NS_COLUMNS if kind == "other" else tuple(BOARD_LABELS)
        by_col = {key: [] for key in keys}
        for task, wf, status, col in rows:
            if col is None or (col == "closed" and (wf.finished_at or task.updated_at.date()) < since):
                continue
            if kind == "other":
                col = NS_FOLD.get(col, col)
            by_col[col].append({
                "task": task, "number": wf.number, "note": SUBSTATUS.get(status, ""),
                "code": codes.get(wf.section, ""), "project_kind": wf.flow == Flow.PROJECT,
                "can_move": can_move(request.user, task, wf, visible_ids),
                "can_delete": can_manage_task(request.user, task),
            })
        context["columns"] = [(key, BOARD_LABELS[key], BOARD_HINTS[key], by_col[key]) for key in keys]

    return render(request, "tasks/task_board.html", context)


@require_POST
@login_required
def task_board_move(request, pk):
    """Doskada kartochkani istalgan ustunga surish (JSON)."""
    from apps.pult.services import PultError, board_column, board_move

    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    try:
        task, wf = board_move(request.user, task, request.POST.get("column", ""))
    except PultError as e:
        return JsonResponse({"ok": False, "error": e.message}, status=e.status)
    return JsonResponse({"ok": True, "column": board_column(wf.status, wf.stage), "status": wf.status})


@login_required
def task_create(request):
    if request.method == "POST":
        form = TaskForm(request.POST, user=request.user)
        form.fields["project"].queryset = visible_projects_for(request.user)
        form.fields["section"].queryset = Section.objects.filter(project__in=visible_projects_for(request.user))
        if form.is_valid():
            task = form.save(commit=False)
            task.creator = request.user
            task.save()
            AuditLog.log(obj=task, action="created", user=request.user)
            if task.assignee:
                ensure_project_member(task.project, task.assignee)
            if task.assignee and task.assignee_id != request.user.id:
                notify_user(
                    task.assignee, "task", _("New task assigned"),
                    _('You were assigned to "%(title)s".') % {"title": task.title},
                    link=f"/tasks/{task.pk}/",
                )
            messages.success(request, _("Task created."))
            return redirect("tasks:detail", pk=task.pk)
    else:
        from apps.pult.nav import allowed_pages

        # «Новая задача» — hamma joyda bitta oyna: Pult «Моя работа» (+ Задача).
        # Pult'ga kira olmaydiganlar uchun eski forma qoladi.
        if "work" in allowed_pages(request.user):
            return redirect(reverse("pult:section_work") + "?new=1")
        project_id = request.GET.get("project")
        initial = {"project": project_id} if project_id else {}
        form = TaskForm(initial=initial, user=request.user)
        form.fields["project"].queryset = visible_projects_for(request.user)
        form.fields["section"].queryset = Section.objects.filter(project__in=visible_projects_for(request.user))
    return render(request, "tasks/task_form.html", {
        "form": form, "is_create": True,
        "task_form_cascade_json": _task_form_cascade_json(request.user),
    })


@login_required
@xframe_options_sameorigin
def task_detail(request, pk):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    if request.method == "POST" and "content" in request.POST:
        comment_form = TaskCommentForm(request.POST)
        if comment_form.is_valid():
            comment = comment_form.save(commit=False)
            comment.task = task
            comment.user = request.user
            comment.save()
            if request.FILES.get("file"):
                _save_attachment(request, task, request.FILES["file"])
            if task.assignee and task.assignee_id != request.user.id:
                notify_user(
                    task.assignee, "comment", _("New comment"),
                    _('%(user)s commented on "%(title)s".') % {"user": request.user.get_short_name(), "title": task.title},
                    link=f"/tasks/{task.pk}/",
                )
            return redirect("tasks:detail", pk=pk)
    else:
        comment_form = TaskCommentForm()

    # Vazifa Pult oqimi bilan yuradi: holat, muddat, ТЗ, hisobot, tekshiruv (pult_card.py).
    return render(request, "tasks/task_detail.html", {
        "task": task,
        "comment_form": comment_form,
        "attachment_form": TaskAttachmentForm(),
        "can_manage": can_manage_task(request.user, task),
        "card": task_card(request.user, task),
    })


def _save_attachment(request, task, upload):
    """Bitta faylni vazifa ilovasi sifatida saqlaydi; xato bo'lsa xabar chiqaradi."""
    if not upload:
        return None
    form = TaskAttachmentForm(data={}, files={"file": upload})
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, f"{upload.name}: {error}")
        return None
    attachment = form.save(commit=False)
    attachment.task = task
    attachment.user = request.user
    attachment.filename = upload.name[:255]
    attachment.file_size = upload.size
    attachment.save()
    # Fayl «Документы» bo'limida ham ko'rinadi (shu loyiha va fan hujjati)
    from .services import mirror_upload_to_documents

    # A temporary upload can be moved by storage during attachment.save().
    from django.core.files import File
    with attachment.file.open("rb") as saved:
        copy = File(saved, name=attachment.filename)
        copy.content_type = getattr(upload, "content_type", "")
        mirror_upload_to_documents(task, copy, request.user)
    return attachment


# Pult harakati formasidan keladigan maydonlar (pult_card._actions bilan bir xil).
PULT_PARAMS = ("days", "note", "what", "q", "tz", "why", "a")


@require_POST
@login_required
def task_pult_action(request, pk):
    """Vazifa sahifasidagi Pult tugmalari: services.run_action / send_report."""
    from apps.pult.services import PultError, ensure_workflow, run_action, send_report

    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    wf = ensure_workflow(task)
    action = request.POST.get("action", "")
    try:
        if action == "report":
            send_report(request.user, [{"id": wf.number, "done": request.POST.get("done")}],
                        (request.POST.get("note") or "").strip())
            messages.success(request, _("Report sent."))
        else:
            params = {k: request.POST.get(k, "") for k in PULT_PARAMS}
            # 📎 bilan biriktirilgan fayllar — vazifa ilovalariga; nomlari ТЗ matniga qo'shiladi.
            saved = [a for a in (_save_attachment(request, task, f) for f in request.FILES.getlist("files")) if a]
            if saved and action == "issue_tz":
                names = "\n".join(f"📎 {a.filename}" for a in saved)
                params["tz"] = f"{params['tz'].strip()}\n{names}".strip()
            params["src"] = request.POST.get("src") == "on"
            params["expect_status"] = request.POST.get("expect_status") or None
            _task, wf = run_action(request.user, wf.number, action, params)
            messages.success(request, _("Saved: %(status)s.") % {"status": STATUS_LABELS.get(wf.status, wf.status)})
    except PultError as e:
        messages.error(request, e.message)
    return redirect("tasks:detail", pk=pk)


@login_required
@xframe_options_sameorigin
def task_update(request, pk):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    if not can_manage_task(request.user, task):
        raise PermissionDenied
    if request.method == "POST":
        old_status = task.status
        old_assignee_id = task.assignee_id
        form = TaskForm(request.POST, instance=task, project=task.project, user=request.user)
        form.fields["project"].queryset = visible_projects_for(request.user)
        form.fields["section"].queryset = Section.objects.filter(project__in=visible_projects_for(request.user))
        if form.is_valid():
            task = form.save()
            AuditLog.log(obj=task, action="updated", user=request.user)
            if task.assignee:
                ensure_project_member(task.project, task.assignee)
            if task.assignee and task.assignee_id != old_assignee_id and task.assignee_id != request.user.id:
                notify_user(
                    task.assignee, "task", _("Task assigned to you"),
                    _('You were assigned to "%(title)s".') % {"title": task.title},
                    link=f"/tasks/{task.pk}/",
                )
            elif task.status != old_status and task.assignee and task.assignee_id != request.user.id:
                notify_user(
                    task.assignee, "task", _("Task status changed"),
                    _('"%(title)s" is now %(status)s.') % {"title": task.title, "status": task.get_status_display()},
                    link=f"/tasks/{task.pk}/",
                )
            messages.success(request, _("Task updated."))
            if request.GET.get("drawer"):
                return redirect(reverse("tasks:detail", args=[pk]) + "?drawer=1&saved=1")
            return redirect("tasks:detail", pk=pk)
    else:
        form = TaskForm(instance=task, project=task.project, user=request.user)
        form.fields["project"].queryset = visible_projects_for(request.user)
        form.fields["section"].queryset = Section.objects.filter(project__in=visible_projects_for(request.user))
    return render(request, "tasks/task_form.html", {
        "form": form, "task": task, "is_create": False,
        "task_form_cascade_json": _task_form_cascade_json(request.user),
    })


@login_required
def task_delete(request, pk):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    if not can_manage_task(request.user, task):
        raise PermissionDenied
    if request.method == "POST":
        AuditLog.log(obj=task, action="deleted", user=request.user, details={"title": task.title})
        task.delete()
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": True})
        messages.success(request, _("Task deleted."))
        return redirect("tasks:board")
    return render(request, "tasks/task_confirm_delete.html", {"task": task})


@require_POST
@login_required
def task_update_status(request, pk):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    status = request.POST.get("status")
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if status not in Task.Status.values:
        if is_ajax:
            return JsonResponse({"ok": False, "error": _("Unknown status.")}, status=400)
        messages.error(request, _("Unknown status."))
        return redirect("tasks:detail", pk=pk)

    if not can_change_task_status(request.user, task, status):
        error = _("You don't have permission to move this task to that status.")
        if is_ajax:
            return JsonResponse({"ok": False, "error": str(error)}, status=403)
        messages.error(request, error)
        return redirect("tasks:detail", pk=pk)

    comment = (request.POST.get("content") or "").strip()
    if status == Task.Status.REVISION and not comment:
        error = _("A comment is required when sending a task back for revision.")
        if is_ajax:
            return JsonResponse({"ok": False, "error": str(error)}, status=400)
        messages.error(request, error)
        return redirect("tasks:detail", pk=pk)

    update_fields = ["status", "updated_at"]
    chosen_reviewer = None
    if status == Task.Status.REVIEW:
        reviewer_id = request.POST.get("reviewer")
        if reviewer_id:
            chosen_reviewer = reviewer_candidates().filter(pk=reviewer_id).first()
            if chosen_reviewer is None:
                error = _("Pick who should check this task.")
                if is_ajax:
                    return JsonResponse({"ok": False, "error": str(error)}, status=400)
                messages.error(request, error)
                return redirect("tasks:detail", pk=pk)
            task.reviewer = chosen_reviewer
            update_fields.append("reviewer")

    task.status = status
    task.save(update_fields=update_fields)
    if chosen_reviewer is not None:
        ensure_project_member(task.project, chosen_reviewer)
        if chosen_reviewer.id != request.user.id:
            notify_user(
                chosen_reviewer, "task", _("Task sent to you for review"),
                _('"%(title)s" is waiting for your review.') % {"title": task.title},
                link=f"/tasks/{task.pk}/",
            )
        messages.success(
            request,
            _("Sent for review to %(user)s.") % {"user": chosen_reviewer.get_short_name()},
        )
    if comment:
        TaskComment.objects.create(task=task, user=request.user, content=comment)
    AuditLog.log(obj=task, action="status_changed", user=request.user, details={"status": status})
    if task.assignee and task.assignee_id != request.user.id:
        notify_user(
            task.assignee, "task", _("Task status changed"),
            _('"%(title)s" is now %(status)s.') % {"title": task.title, "status": task.get_status_display()},
            link=f"/tasks/{task.pk}/",
        )
    if is_ajax:
        return JsonResponse({"ok": True, "status": task.status})
    return redirect("tasks:detail", pk=pk)


@require_POST
@login_required
def task_send_for_approval(request, pk):
    """The reviewer passes a checked task on to the project's GIP. The task
    stays in review until the GIP signs it off in the Approvals section — only
    then does it become approved."""
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    reviewer = resolve_reviewer(task)
    is_reviewer = is_privileged(request.user) or (reviewer is not None and reviewer.id == request.user.id)
    if not is_reviewer or task.status != Task.Status.REVIEW:
        raise PermissionDenied

    document = submit_task_for_approval(task, request.user)
    if document is None:
        messages.error(request, _("This project has no GIP assigned to sign work off."))
    else:
        approver = document.approval_stages.last().reviewer
        messages.success(
            request,
            _("Sent to %(user)s for approval. The task will be approved once they sign it off.")
            % {"user": approver.get_short_name()},
        )
    return redirect("tasks:detail", pk=pk)


@login_required
@require_POST
def task_comment_delete(request, pk, comment_id):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    comment = get_object_or_404(TaskComment, pk=comment_id, task=task)
    if comment.user_id != request.user.id and not request.user.is_superuser:
        raise PermissionDenied
    comment.delete()
    return redirect("tasks:detail", pk=pk)


@login_required
def task_attachment_upload(request, pk):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    if request.method == "POST":
        _save_attachment(request, task, request.FILES.get("file"))
    return redirect("tasks:detail", pk=pk)


@login_required
def task_attachment_download(request, pk, attachment_id):
    """Ilovani vazifaning ko'rinish qoidasi bo'yicha beradi — shablondagi
    ``att.file.url`` havolasi hech qanday tekshiruvdan o'tmasdi."""
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    attachment = get_object_or_404(TaskAttachment, pk=attachment_id, task=task)
    try:
        file_handle = attachment.file.open("rb")
    except FileNotFoundError:
        raise Http404
    return FileResponse(
        file_handle, as_attachment=True,
        filename=(attachment.filename or attachment.file.name).rsplit("/", 1)[-1],
    )


@login_required
@require_POST
def task_attachment_delete(request, pk, attachment_id):
    task = get_object_or_404(_visible_tasks(request.user), pk=pk)
    attachment = get_object_or_404(TaskAttachment, pk=attachment_id, task=task)
    if attachment.user_id != request.user.id and not request.user.is_superuser:
        raise PermissionDenied
    attachment.file.delete(save=False)
    attachment.delete()
    return redirect("tasks:detail", pk=pk)
