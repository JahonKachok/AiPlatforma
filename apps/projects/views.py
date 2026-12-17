import io
import logging
import zipfile
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import FieldDoesNotExist, PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import Discipline, User
from apps.core.json_utils import script_json
from apps.documents.archivist import (
    open_file, queue_drive_trash, queue_project_folders, queue_project_pull, source_folder_links,
)
from apps.documents.models import AuditLog, Document, DocumentVersion
from apps.documents.services import SOURCE_DOC_TYPES
from apps.finance.forms import FinancialRecordForm
from apps.finance.permissions import can_manage_finance
from apps.notifications.models import NotificationType
from apps.notifications.services import notify_user
from apps.tasks.models import Task, sanitize_path_segment

from .excel_import import InvalidExcelStructureError, build_subobjects_import_template, import_subobjects_from_excel
from .forms import (
    ProjectForm, ProjectMemberForm, ProjectWizardDocumentForm,
    SectionForm, SubObjectDisciplineForm, SubObjectForm,
)
from .models import Project, ProjectMember, SubObject, SubObjectDiscipline
from .permissions import can_confirm_project, can_create_project, can_edit_project, visible_projects_for
from .queries import attach_card_fields, attach_schedule_fields, card_queryset
from .services import ensure_discipline_task
from .uz_regions import REGION_CENTERS

logger = logging.getLogger(__name__)

# Loyihalar ro'yxatidagi «holat» filtri uchun soxta qiymat: tasdiq kutayotganlar.
PENDING_STATUS = "pending"


def get_wizard_doc_types():
    return list(SOURCE_DOC_TYPES)


def _wizard_discipline_query(sub_object):
    """GET query string that re-selects a sub-object (and its parent, if it's a pod object)
    on the wizard disciplines step after a redirect."""
    if sub_object.parent_id:
        return f"sub_object={sub_object.parent_id}&pod_object={sub_object.pk}"
    return f"sub_object={sub_object.pk}"


def _apply_discipline_weight_updates(sub_object, post_data):
    """Parse weight_<pk>/progress_<pk> fields for sub_object's disciplines out of post_data
    and persist them. Weight is required for an assignment to be touched; progress is only
    updated when the caller actually posts a progress_<pk> field for it (the project-setup
    wizard only collects weights — progress is tracked later, once work is underway).
    Returns an error message on failure (nothing is saved), or None on success. A no-op if
    post_data carries no weight fields for this sub_object at all (e.g. the wizard's
    "continue" button was submitted with no object selected)."""
    assignments = list(SubObjectDiscipline.objects.filter(sub_object=sub_object))
    if not assignments or not any(f"weight_{a.pk}" in post_data for a in assignments):
        return None

    updates = []
    for assignment in assignments:
        raw_weight = post_data.get(f"weight_{assignment.pk}")
        if raw_weight is None:
            continue
        try:
            weight = int(raw_weight)
        except (TypeError, ValueError):
            return _("Weight must be a whole number.")
        if not (0 <= weight <= 100):
            return _("Weight must be between 0 and 100.")
        assignment.weight = weight

        raw_progress = post_data.get(f"progress_{assignment.pk}")
        if raw_progress is not None:
            try:
                progress = int(raw_progress)
            except (TypeError, ValueError):
                return _("Progress must be a whole number.")
            if not (0 <= progress <= 100):
                return _("Progress must be between 0 and 100.")
            assignment.progress = progress

        updates.append(assignment)

    if updates:
        SubObjectDiscipline.objects.bulk_update(updates, ["weight", "progress"])
    return None


def _next_or(request, project, fallback_url):
    """Actions on the structure tab (project_detail) submit next=detail so they land back
    on that tab instead of the wizard page these views were originally written for."""
    if request.POST.get("next") == "detail":
        return reverse("projects:detail", args=[project.pk]) + "#tab-structure"
    return fallback_url

REGION_CENTERS_JSON = script_json(REGION_CENTERS)

TRACKED_FIELDS = [
    "name", "description", "client_name", "client_contact", "region", "district", "address",
    "stage", "status", "start_date", "deadline", "budget", "paid_amount", "show_on_site",
]


def _pct(part, whole):
    """Ulush foizi — KPI kartochkalaridagi kichik ko'rsatkich uchun."""
    return round(part / whole * 100) if whole else 0


@login_required
def project_list(request):
    visible = visible_projects_for(request.user)
    projects = visible

    status = request.GET.get("status")
    if status == PENDING_STATUS:
        # soxta holat: rahbar tasdiqlamagan loyihalar
        projects = projects.filter(confirmed_at__isnull=True)
    elif status:
        projects = projects.filter(status=status)
    # "Bosqich" filtri (Eskiz loyiha, Ishchi loyiha, ...).
    # Modelda mavjud yagona kategoriya o'qi shu, yangi maydon o'ylab
    # topilmadi (kartochka pastida ham aynan shu ko'rsatiladi).
    stage = request.GET.get("stage")
    if stage:
        projects = projects.filter(stage=stage)
    search = request.GET.get("search")
    if search:
        projects = projects.filter(
            Q(name__icontains=search) | Q(client_name__icontains=search)
        )

    # Kartochka uchun kerakli hamma narsa (rasm, progress, a'zolar) —
    # dashboard bilan umumiy yordamchi orqali, bitta progress algoritmi bilan.
    projects = card_queryset(projects)

    view_mode = "list" if request.GET.get("view") == "list" else "grid"

    paginator = Paginator(projects, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    today = date.today()
    attach_card_fields(page_obj, today=today)
    attach_schedule_fields(page_obj, today=today)

    total = visible.count()
    overdue = visible.filter(status=Project.Status.ACTIVE, deadline__lt=today).count()
    recent = visible.filter(created_at__date__gte=today - timedelta(days=30)).count()
    pending = visible.filter(confirmed_at__isnull=True).count()
    by_status = dict(visible.order_by().values_list("status").annotate(n=Count("pk")))
    active = by_status.get(Project.Status.ACTIVE, 0)

    # Ixcham qator: «Всего» + «Все статусы» ro'yxatidagi har bir holat (bosilsa — shu holat filtri).
    status_tones = {
        Project.Status.ACTIVE: "green", Project.Status.ON_HOLD: "amber",
        Project.Status.COMPLETED: "purple", Project.Status.CANCELLED: "muted",
    }
    kpi_cards = [
        {"key": "total", "tone": "blue", "label": _("Total projects"), "value": total,
         "hint": _("%(n)s new in 30 days") % {"n": recent}, "href": "?", "active": not status},
    ]
    for value, label in Project.Status.choices:
        n = by_status.get(value, 0)
        kpi_cards.append({"key": value, "tone": status_tones.get(value, "blue"), "label": label, "value": n,
                          "hint": _("%(n)s%% of all") % {"n": _pct(n, total)},
                          "href": f"?status={value}", "active": status == value})
    kpi_cards.append({"key": "overdue", "tone": "red", "label": _("Deadline passed"), "value": overdue,
                      "hint": _("%(n)s%% of active") % {"n": _pct(overdue, active)}})
    if pending:
        kpi_cards.append({"key": "pending", "tone": "amber", "label": _("Awaiting confirmation"), "value": pending,
                          "hint": _("Only a manager can confirm the project."), "href": f"?status={PENDING_STATUS}",
                          "active": status == PENDING_STATUS})

    return render(request, "projects/project_list.html", {
        "page_obj": page_obj,
        "status": status or "",
        "stage": stage or "",
        "search": search or "",
        "view_mode": view_mode,
        "statuses": Project.Status.choices,
        "stages": Project.Stage.choices,
        "can_create": can_create_project(request.user),
        "kpi_cards": kpi_cards,
        "can_view_budget": can_manage_finance(request.user),
    })


@login_required
def project_create(request):
    if not can_create_project(request.user):
        raise PermissionDenied
    if request.method == "POST":
        form = ProjectForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            project = form.save(commit=False)
            project.created_by = request.user
            project.save()
            ProjectMember.objects.get_or_create(
                project=project, user=request.user, defaults={"role_in_project": "owner"}
            )
            gip = form.cleaned_data.get("gip")
            if gip:
                ProjectMember.objects.update_or_create(
                    project=project, user=gip, defaults={"role_in_project": "gip"}
                )
            AuditLog.log(obj=project, action="created", user=request.user)
            queue_project_folders(project)
            messages.success(request, _("Project created."))
            return redirect("projects:wizard_documents", pk=project.pk)
    else:
        form = ProjectForm(user=request.user)
    return render(request, "projects/project_form.html", {
        "form": form, "is_create": True, "region_centers_json": REGION_CENTERS_JSON,
    })


def _pct(part, whole):
    return round(part / whole * 100) if whole else 0


def _project_task_stats(project, today=None):
    """The one task tally the whole overview page reads.

    ``overdue`` is ``Task.is_overdue`` written as a queryset filter (a deadline
    in the past on a task that is neither completed nor approved), so the
    progress ring, the mini cards and the statistics panel cannot drift apart:
    they are all fed from this dict.
    """
    today = today or date.today()
    tasks = project.tasks.all()
    total = tasks.count()
    completed = tasks.filter(status=Task.Status.COMPLETED).count()
    in_progress = tasks.filter(status=Task.Status.IN_PROGRESS).count()
    overdue = tasks.filter(deadline__lt=today).exclude(
        status__in=(Task.Status.COMPLETED, Task.Status.APPROVED),
    ).count()
    return {
        "total": total,
        "completed": completed,
        "in_progress": in_progress,
        "overdue": overdue,
        "total_pct": 100 if total else 0,
        "completed_pct": _pct(completed, total),
        "in_progress_pct": _pct(in_progress, total),
        "overdue_pct": _pct(overdue, total),
    }


@login_required
def project_detail(request, pk):
    project = get_object_or_404(
        Project.objects.prefetch_related(
            "members__user", "sub_objects__sections__discipline", "sections__discipline",
            "sub_objects__pod_objects__disciplines__discipline",
            "sub_objects__pod_objects__disciplines__assignee",
            "sub_objects__disciplines__discipline",
            "sub_objects__disciplines__assignee",
        ),
        pk=pk,
    )
    if project not in visible_projects_for(request.user):
        raise PermissionDenied

    orphan_sections = [section for section in project.sections.all() if not section.sub_object_id]

    discipline_ids = {section.discipline_id for section in project.sections.all()}
    employees_by_discipline = {}
    if discipline_ids:
        qualified_users = User.objects.filter(
            disciplines__in=discipline_ids, is_active=True,
        ).distinct().prefetch_related("disciplines")
        for user in qualified_users:
            for discipline in user.disciplines.all():
                if discipline.id in discipline_ids:
                    employees_by_discipline.setdefault(discipline.id, []).append(user)

    for sub_object in project.sub_objects.all():
        for section in sub_object.sections.all():
            section.qualified_employees = employees_by_discipline.get(section.discipline_id, [])
    for section in orphan_sections:
        section.qualified_employees = employees_by_discipline.get(section.discipline_id, [])

    # Objects & sub-objects tab: a SubObject with parent=None is an "Object" (Объект),
    # one with a parent is a "Pod object" (Подобъект) — build the object -> pod-object tree here
    # instead of listing all SubObjects flat, and work out which disciplines each leaf node
    # (a pod object, or an object with no pod objects) can still have added.
    all_disciplines = list(Discipline.objects.all().order_by("code"))
    top_objects = [obj for obj in project.sub_objects.all() if obj.parent_id is None]

    def _attach_available_disciplines(target):
        assigned_ids = {d.discipline_id for d in target.disciplines.all()}
        target.available_disciplines = [d for d in all_disciplines if d.id not in assigned_ids]

    for obj in top_objects:
        _attach_available_disciplines(obj)
        for pod in obj.pod_objects.all():
            _attach_available_disciplines(pod)

    # Maps discipline id -> list of active users with that discipline, used client-side to
    # populate the "assignee" dropdown once a discipline is picked for a pod/object.
    discipline_users = {}
    for user in User.objects.filter(is_active=True).prefetch_related("disciplines"):
        for discipline in user.disciplines.all():
            discipline_users.setdefault(str(discipline.id), []).append(
                {"id": str(user.id), "name": user.full_name or user.email}
            )

    tasks = project.tasks.select_related("assignee")[:6]
    task_stats = _project_task_stats(project)
    can_view_finance = can_manage_finance(request.user)
    records, income, expense = [], 0, 0
    if can_view_finance:
        records = project.financial_records.all()[:20]
        income = sum(r.amount for r in project.financial_records.filter(type="income"))
        expense = sum(r.amount for r in project.financial_records.filter(type="expense"))

    doc_type_keys = [key for key, _label in get_wizard_doc_types()]
    documents_by_type = {}
    for doc in Document.objects.filter(project=project, doc_type__in=doc_type_keys).order_by("-created_at"):
        documents_by_type.setdefault(doc.doc_type, []).append(doc)
    source_files_checklist = [
        {"key": key, "label": label, "documents": documents_by_type.get(key, [])}
        for key, label in get_wizard_doc_types()
    ]

    # «Состав» va «График» Pult'dan iframe'da ochiladi — faqat ruxsati borlarga.
    from apps.pult.nav import allowed_pages
    from apps.pult.plan import schedule_summary

    pult_pages = set(allowed_pages(request.user))

    return render(request, "projects/project_detail.html", {
        "project": project,
        "tasks": tasks,
        "task_stats": task_stats,
        # The other progress algorithm the project already has: the weighted
        # discipline roll-up (Project.progress). None when weights are unset.
        "section_progress": project.progress,
        "records": records,
        "income": income,
        "expense": expense,
        "can_edit": can_edit_project(request.user, project),
        "can_confirm": can_confirm_project(request.user),
        "can_view_finance": can_view_finance,
        "orphan_sections": orphan_sections,
        "top_objects": top_objects,
        "discipline_users": discipline_users,
        "sub_object_form": SubObjectForm(),
        "section_form": SectionForm(project=project),
        "member_form": ProjectMemberForm(),
        "record_form": FinancialRecordForm(),
        "source_files_checklist": source_files_checklist,
        "schedule": schedule_summary(project),
        "pult_pages": pult_pages,
        "location_recipients": _telegram_recipients(),
    })


@login_required
def project_update(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied

    before = {f: getattr(project, f) for f in TRACKED_FIELDS}
    if request.method == "POST":
        form = ProjectForm(request.POST, request.FILES, instance=project, user=request.user)
        if form.is_valid():
            project = form.save()
            after = {f: getattr(project, f) for f in TRACKED_FIELDS}
            changes = {f: [str(before[f]), str(after[f])] for f in TRACKED_FIELDS if before[f] != after[f]}
            if changes:
                AuditLog.log(obj=project, action="updated", user=request.user, details=changes)
            messages.success(request, _("Project updated."))
            return redirect("projects:wizard_documents", pk=project.pk)
    else:
        form = ProjectForm(instance=project, user=request.user)
    return render(request, "projects/project_form.html", {
        "form": form, "project": project, "is_create": False, "region_centers_json": REGION_CENTERS_JSON,
    })


@login_required
def project_delete(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    if request.method == "POST":
        AuditLog.log(obj=project, action="deleted", user=request.user)
        project.delete()
        messages.success(request, _("Project deleted."))
        return redirect("projects:list")
    return render(request, "projects/project_confirm_delete.html", {"project": project})


# Loyiha tarixida ko'rinadigan fayl amallari.
HISTORY_DOCUMENT_ACTIONS = (
    "uploaded", "new_version", "status_changed", "quick_approved",
    "approval_approved", "approval_rejected", "approval_revision",
)


def _history_changes(details):
    """Jurnal tafsilotini o'qiladigan qatorlarga aylantiradi: «Byudjet: 1 → 2»."""
    if not isinstance(details, dict):
        return [str(details)] if details else []
    rows = []
    for key, value in details.items():
        if key == "file":
            rows.append(str(value))
            continue
        try:
            label = Project._meta.get_field(key).verbose_name
        except FieldDoesNotExist:
            label = key
        if isinstance(value, list) and len(value) == 2:
            before, after = ("—" if v in (None, "", "None") else v for v in value)
            rows.append(f"{label}: {before} → {after}")
        else:
            rows.append(f"{label}: {value}")
    return rows


@login_required
def project_history(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if project not in visible_projects_for(request.user):
        raise PermissionDenied
    from django.contrib.contenttypes.models import ContentType
    # Loyihaning o'z yozuvlari + uning fayllari bilan bo'lgan o'zgarishlar
    # (yuklash, yangi versiya, tasdiqlash). Yuklab olishlar tarixni to'ldirib yubormasin.
    documents = {str(pk): name for pk, name in project.documents.values_list("pk", "name")}
    entries = AuditLog.objects.filter(
        Q(content_type=ContentType.objects.get_for_model(Project), object_id=str(project.pk))
        | Q(content_type=ContentType.objects.get_for_model(Document), object_id__in=list(documents),
            action__in=HISTORY_DOCUMENT_ACTIONS)
    ).select_related("user")[:200]
    entries = list(entries)
    for entry in entries:
        if entry.object_id in documents and entry.object_id != str(project.pk):
            entry.changes = [documents[entry.object_id]]
        else:
            entry.changes = _history_changes(entry.details)
    # ?panel=1 — loyiha sahifasidagi yon panel uchun faqat ro'yxatning o'zi.
    template = "projects/_history_list.html" if request.GET.get("panel") else "projects/project_history.html"
    return render(request, template, {"project": project, "entries": entries})


@login_required
def project_add_member(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    if request.method == "POST":
        form = ProjectMemberForm(request.POST)
        if form.is_valid():
            member = form.save(commit=False)
            member.project = project
            if not ProjectMember.objects.filter(project=project, user=member.user).exists():
                member.save()
                messages.success(request, _("Member added."))
            else:
                messages.error(request, _("This user is already a member."))
    return redirect("projects:detail", pk=pk)


@login_required
def project_remove_member(request, pk, user_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    ProjectMember.objects.filter(project=project, user_id=user_id).delete()
    messages.success(request, _("Member removed."))
    return redirect("projects:detail", pk=pk)


@login_required
def project_add_subobject(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    if request.method == "POST":
        form = SubObjectForm(request.POST)
        if form.is_valid():
            sub_object = form.save(commit=False)
            sub_object.project = project
            sub_object.save()
            messages.success(request, _("Sub-object added."))
    return redirect("projects:detail", pk=pk)


@login_required
def project_add_section(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    if request.method == "POST":
        form = SectionForm(request.POST, project=project)
        if form.is_valid():
            section = form.save(commit=False)
            section.project = project
            section.save()
            messages.success(request, _("Section added."))
    return redirect("projects:detail", pk=pk)


@login_required
def project_wizard_subobjects(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied

    if request.method == "POST":
        messages.success(request, _("Project structure saved."))
        return redirect("projects:wizard_disciplines", pk=pk)

    sub_objects = list(project.sub_objects.filter(parent__isnull=True))
    selected_id = request.GET.get("sub_object") or (str(sub_objects[0].pk) if sub_objects else None)
    selected = next((s for s in sub_objects if str(s.pk) == str(selected_id)), None) if selected_id else None

    pod_objects = []
    if selected:
        pod_objects = list(selected.pod_objects.all())

    return render(request, "projects/project_wizard_subobjects.html", {
        "project": project, "sub_objects": sub_objects, "selected": selected,
        "pod_objects": pod_objects,
    })


@login_required
def project_wizard_disciplines(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied

    if request.method == "POST":
        target_id = request.POST.get("target_id")
        if target_id:
            target = get_object_or_404(SubObject, pk=target_id, project=project)
            error = _apply_discipline_weight_updates(target, request.POST)
            if error:
                messages.error(request, error)
                base_url = reverse("projects:wizard_disciplines", args=[pk])
                query = _wizard_discipline_query(target)
                return redirect(f"{base_url}?{query}")

        assignments = SubObjectDiscipline.objects.filter(
            sub_object__project=project, assignee__isnull=False,
        ).select_related("assignee", "discipline", "sub_object")
        for assignment in assignments:
            notify_user(
                assignment.assignee, NotificationType.SYSTEM,
                _("Assigned to a project section"),
                _("You were assigned to %(discipline)s on %(sub_object)s.") % {
                    "discipline": assignment.discipline.name, "sub_object": assignment.sub_object.name,
                },
                link=f"/projects/{project.pk}/",
            )
        messages.success(request, _("Disciplines saved."))
        return redirect("projects:wizard_documents", pk=pk)

    sub_objects = list(project.sub_objects.filter(parent__isnull=True))
    selected_id = request.GET.get("sub_object") or (str(sub_objects[0].pk) if sub_objects else None)
    selected = next((s for s in sub_objects if str(s.pk) == str(selected_id)), None) if selected_id else None

    pod_objects = []
    selected_pod = None
    if selected:
        pod_objects = list(selected.pod_objects.all())
        pod_id = request.GET.get("pod_object")
        selected_pod = next((p for p in pod_objects if str(p.pk) == str(pod_id)), None) if pod_id else None

    target = selected_pod or selected
    assignments = []
    available_disciplines = []
    if target:
        assignments = list(
            SubObjectDiscipline.objects.filter(sub_object=target).select_related("discipline")
        )
        assigned_ids = {a.discipline_id for a in assignments}
        available_disciplines = list(Discipline.objects.exclude(id__in=assigned_ids))

    return render(request, "projects/project_wizard_disciplines.html", {
        "project": project, "sub_objects": sub_objects, "selected": selected,
        "pod_objects": pod_objects, "selected_pod": selected_pod, "target": target,
        "assignments": assignments, "available_disciplines": available_disciplines,
    })


@login_required
def wizard_subobject_quick_create(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    name = request.POST.get("name", "").strip()
    base_url = reverse("projects:wizard_subobjects", args=[pk])
    if not name:
        messages.error(request, _("Name is required."))
        return redirect(base_url)
    sub_object = SubObject.objects.create(project=project, name=name)
    return redirect(f"{base_url}?sub_object={sub_object.pk}")


@login_required
def wizard_pod_object_quick_create(request, pk, sub_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    parent = get_object_or_404(SubObject, pk=sub_id, project=project)
    name = request.POST.get("name", "").strip()
    base_url = reverse("projects:wizard_subobjects", args=[pk])
    if not name:
        messages.error(request, _("Name is required."))
        return redirect(_next_or(request, project, f"{base_url}?sub_object={sub_id}"))
    SubObject.objects.create(project=project, parent=parent, name=name)
    return redirect(_next_or(request, project, f"{base_url}?sub_object={sub_id}"))


@login_required
def wizard_subobjects_import_template(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    wb = build_subobjects_import_template()
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = 'attachment; filename="object_structure_template.xlsx"'
    wb.save(response)
    return response


@login_required
def wizard_subobjects_import(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    base_url = reverse("projects:wizard_subobjects", args=[pk])
    uploaded = request.FILES.get("file")
    if not uploaded:
        messages.error(request, _("Choose a file to upload."))
        return redirect(base_url)
    try:
        objects_created, pods_created = import_subobjects_from_excel(project, uploaded)
    except InvalidExcelStructureError as exc:
        messages.error(request, str(exc))
        return redirect(base_url)
    messages.success(
        request,
        _("Imported: %(objects)d objects, %(pods)d pod objects.")
        % {"objects": objects_created, "pods": pods_created},
    )
    return redirect(base_url)


@login_required
def wizard_discipline_assign(request, pk, sub_id, discipline_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    sub_object = get_object_or_404(SubObject, pk=sub_id, project=project)
    discipline = get_object_or_404(Discipline, pk=discipline_id)
    instance = SubObjectDiscipline.objects.filter(sub_object=sub_object, discipline=discipline).first()
    form = SubObjectDisciplineForm(request.POST, instance=instance, discipline=discipline)
    base_url = reverse("projects:wizard_disciplines", args=[pk])
    query = _wizard_discipline_query(sub_object)
    if form.is_valid():
        assignment = form.save(commit=False)
        assignment.sub_object = sub_object
        assignment.discipline = discipline
        assignment.save()
        task = ensure_discipline_task(assignment, request.user)
        if task is not None:
            messages.success(
                request,
                _('Section saved. Task "%(title)s" was created for %(user)s.')
                % {"title": task.title, "user": assignment.assignee.get_short_name()},
            )
        else:
            messages.success(request, _("Section saved."))
    else:
        messages.error(request, form.errors.as_text())
    return redirect(_next_or(request, project, f"{base_url}?{query}"))


@login_required
def wizard_discipline_bulk_add(request, pk, sub_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    sub_object = get_object_or_404(SubObject, pk=sub_id, project=project)
    base_url = reverse("projects:wizard_disciplines", args=[pk])
    query = _wizard_discipline_query(sub_object)
    discipline_ids = request.POST.getlist("disciplines")
    if not discipline_ids:
        messages.error(request, _("Select at least one discipline."))
        return redirect(f"{base_url}?{query}")
    for discipline in Discipline.objects.filter(id__in=discipline_ids):
        SubObjectDiscipline.objects.get_or_create(sub_object=sub_object, discipline=discipline)
    messages.success(request, _("Disciplines added."))
    return redirect(f"{base_url}?{query}")


@login_required
def wizard_discipline_remove(request, pk, sub_id, discipline_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    sub_object = get_object_or_404(SubObject, pk=sub_id, project=project)
    base_url = reverse("projects:wizard_disciplines", args=[pk])
    query = _wizard_discipline_query(sub_object)
    SubObjectDiscipline.objects.filter(sub_object=sub_object, discipline_id=discipline_id).delete()
    messages.success(request, _("Discipline removed."))
    return redirect(_next_or(request, project, f"{base_url}?{query}"))


@login_required
def wizard_discipline_weights_save(request, pk, sub_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project) or request.method != "POST":
        raise PermissionDenied
    sub_object = get_object_or_404(SubObject, pk=sub_id, project=project)
    base_url = reverse("projects:wizard_disciplines", args=[pk])
    query = _wizard_discipline_query(sub_object)

    error = _apply_discipline_weight_updates(sub_object, request.POST)
    if error:
        messages.error(request, error)
        return redirect(f"{base_url}?{query}")

    messages.success(request, _("Weights and progress saved."))
    return redirect(f"{base_url}?{query}")


@login_required
def project_wizard_documents(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    doc_type_keys = [key for key, _label in get_wizard_doc_types()]
    documents_by_type = {}
    for doc in Document.objects.filter(project=project, doc_type__in=doc_type_keys).order_by("-created_at"):
        documents_by_type.setdefault(doc.doc_type, []).append(doc)
    # Ikki tomonlama sinxron: platformaga yuklangan fayl Drive'dagi shu turdagi papkaga
    # tushadi (signal), Drive papkasiga qo'yilgani esa sahifa ochilganda olib kelinadi.
    queue_project_pull(project)
    folders = source_folder_links(project)
    checklist = [
        {"key": key, "label": label, "documents": documents_by_type.get(key, []), "drive_url": folders.get(key, "")}
        for key, label in get_wizard_doc_types()
    ]
    return render(request, "projects/project_wizard_documents.html", {
        "project": project, "checklist": checklist, "drive_on": bool(folders) or _drive_configured(),
    })


def _drive_configured():
    from apps.documents import drive

    return drive.is_configured()


@login_required
def project_documents_download_zip(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if project not in visible_projects_for(request.user):
        raise PermissionDenied
    wizard_doc_types = get_wizard_doc_types()
    doc_type_keys = [key for key, _label in wizard_doc_types]
    label_map = {key: str(label) for key, label in wizard_doc_types}
    documents = Document.objects.filter(project=project, doc_type__in=doc_type_keys).exclude(file="")
    if not documents.exists():
        messages.error(request, _("There are no source files to download yet."))
        return redirect("projects:detail", pk=pk)

    buffer = io.BytesIO()
    used_names = set()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for document in documents:
            label = label_map.get(document.doc_type, document.doc_type or "Boshqa")
            folder = "/".join(sanitize_path_segment(part.strip()) for part in label.split(" / "))
            filename = document.name or f"{document.pk}"
            arcname = f"{folder}/{filename}"
            if arcname in used_names:
                stem, _dot, ext = filename.rpartition(".")
                filename = f"{stem or filename}-{document.pk.hex[:8]}{('.' + ext) if ext else ''}"
                arcname = f"{folder}/{filename}"
            used_names.add(arcname)
            try:
                with open_file(document) as fh:
                    archive.writestr(arcname, fh.read())
            except FileNotFoundError:
                continue

    response = HttpResponse(buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{project.name}-source-files.zip"'
    return response


@login_required
def project_wizard_document_upload(request, pk):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    if request.method != "POST":
        raise PermissionDenied
    doc_type = request.POST.get("doc_type")
    if doc_type not in [key for key, _label in get_wizard_doc_types()]:
        return JsonResponse({"error": _("Unknown document type.")}, status=400)

    uploaded_files = request.FILES.getlist("file")
    if not uploaded_files:
        return JsonResponse({"error": _("No file was uploaded.")}, status=400)

    created = []
    for uploaded in uploaded_files:
        form = ProjectWizardDocumentForm(request.POST, {"file": uploaded})
        if not form.is_valid():
            return JsonResponse({"error": " ".join(form.errors.get("file", []))}, status=400)

    for uploaded in uploaded_files:
        document = Document.objects.create(
            project=project, uploaded_by=request.user, doc_type=doc_type,
            name=uploaded.name, file=uploaded, file_size=uploaded.size,
            mime_type=getattr(uploaded, "content_type", "") or "",
        )
        DocumentVersion.objects.create(
            document=document, version_number=document.version,
            file=document.file, file_size=document.file_size, uploaded_by=request.user,
        )
        AuditLog.log(obj=document, action="uploaded", user=request.user)
        created.append({"id": str(document.pk), "name": document.name})

    return JsonResponse({"documents": created})


@login_required
def project_wizard_document_delete(request, pk, doc_id):
    project = get_object_or_404(Project, pk=pk)
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    if request.method != "POST":
        raise PermissionDenied
    document = get_object_or_404(Document, pk=doc_id, project=project)
    if document.file:
        document.file.delete(save=False)
    AuditLog.log(obj=project, action="file_deleted", user=request.user, details={"file": document.name})
    queue_drive_trash(document)
    document.delete()
    return JsonResponse({"ok": True})


@login_required
def project_wizard_confirm(request, pk):
    project = get_object_or_404(
        Project.objects.prefetch_related("sub_objects__sections__discipline"), pk=pk,
    )
    if not can_edit_project(request.user, project):
        raise PermissionDenied
    doc_type_keys = [key for key, _label in get_wizard_doc_types()]
    documents = Document.objects.filter(project=project, doc_type__in=doc_type_keys)
    can_confirm = can_confirm_project(request.user)
    if request.method == "POST":
        link = reverse("projects:wizard_confirm", args=[project.pk])
        if can_confirm:
            if project.awaiting_confirmation:
                project.confirmed_at, project.confirmed_by = timezone.now(), request.user
                project.save(update_fields=["confirmed_at", "confirmed_by", "updated_at"])
                AuditLog.log(obj=project, action="wizard_completed", user=request.user)
                author = project.created_by
                if author and author.pk != request.user.pk and author.is_active:
                    _safe_notify(
                        author, NotificationType.APPROVAL, _("Project confirmed"),
                        _('%(manager)s confirmed the project "%(project)s".') % {
                            "manager": request.user.full_name or request.user.email, "project": project.name,
                        },
                        link=reverse("projects:detail", args=[project.pk]),
                    )
                messages.success(request, _("Project confirmed."))
            else:
                messages.success(request, _("Project saved."))
            return redirect("projects:detail", pk=pk)
        # Rahbar bo'lmagan: tasdiq so'rovi barcha rahbarlarga yuboriladi.
        if not project.awaiting_confirmation:
            return redirect("projects:detail", pk=pk)
        project.confirm_requested_at = timezone.now()
        project.save(update_fields=["confirm_requested_at", "updated_at"])
        AuditLog.log(obj=project, action="confirmation_requested", user=request.user)
        managers = User.objects.filter(is_active=True).filter(
            Q(is_superuser=True) | Q(role__in=[User.Role.ADMIN, User.Role.MANAGER]),
        ).exclude(pk=request.user.pk)
        for manager in managers:
            _safe_notify(
                manager, NotificationType.APPROVAL, _("Project awaits confirmation"),
                _('%(user)s asks you to confirm the project "%(project)s".') % {
                    "user": request.user.full_name or request.user.email, "project": project.name,
                },
                link=link,
            )
        messages.success(request, _("Sent to the manager for confirmation."))
        return redirect("projects:detail", pk=pk)
    return render(request, "projects/project_wizard_confirm.html", {
        "project": project, "documents": documents, "can_confirm": can_confirm,
    })


def _safe_notify(user, ntype, title, message, link=None):
    """Xabar yuborilmasa ham (Celery/Telegram ishlamay qolsa) asosiy amal buzilmasin."""
    try:
        notify_user(user, ntype, title, message, link=link)
    except Exception:  # noqa: BLE001
        logger.exception("Notification to %s failed", user.pk)


def _telegram_recipients():
    return (
        User.objects.filter(is_active=True).exclude(telegram_chat_id__isnull=True).exclude(telegram_chat_id="")
        .order_by("full_name")
    )


@login_required
def project_set_location(request, pk):
    """Loyiha sahifasidagi «Локация»: xaritada bosilgan nuqtani saqlaydi."""
    project = get_object_or_404(Project, pk=pk)
    if request.method != "POST" or not can_edit_project(request.user, project):
        raise PermissionDenied
    back = reverse("projects:detail", args=[project.pk])
    try:
        lat = float(request.POST.get("latitude", ""))
        lng = float(request.POST.get("longitude", ""))
    except ValueError:
        messages.error(request, _("Click the map to pin the location."))
        return redirect(back)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        messages.error(request, _("Click the map to pin the location."))
        return redirect(back)
    project.latitude, project.longitude = round(lat, 6), round(lng, 6)
    project.save(update_fields=["latitude", "longitude", "updated_at"])
    AuditLog.log(obj=project, action="updated", user=request.user, details={"location": f"{lat:.6f}, {lng:.6f}"})
    messages.success(request, _("The location was saved."))
    return redirect(back)


@login_required
def project_send_location(request, pk):
    """Loyiha lokatsiyasini tanlangan xodimning Telegram'iga yuboradi."""
    from apps.telegram_bot.services import send_location

    project = get_object_or_404(Project, pk=pk)
    if request.method != "POST" or project not in visible_projects_for(request.user):
        raise PermissionDenied
    back = reverse("projects:detail", args=[project.pk])
    if project.latitude is None or project.longitude is None:
        messages.error(request, _("No location was pinned for this project."))
        return redirect(back)
    recipient = _telegram_recipients().filter(pk=request.POST.get("recipient") or request.user.pk).first()
    if recipient is None:
        messages.error(request, _("The recipient has not linked Telegram."))
        return redirect(back)
    caption = f"📍 {project.name}" + (f"\n{project.address}" if project.address else "")
    if send_location(recipient.telegram_chat_id, project.latitude, project.longitude, caption):
        AuditLog.log(obj=project, action="location_sent", user=request.user, details={"to": recipient.get_short_name()})
        messages.success(request, _("The location was sent to %(name)s in Telegram.") % {"name": recipient.get_short_name()})
    else:
        messages.error(request, _("Telegram did not accept the message. Check the bot settings."))
    return redirect(back)
