import logging

from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.documents.models import ApprovalStage, AuditLog, Document, DocumentStatus, DocumentVersion
from apps.documents.services import resolve_gip_reviewer, resolve_project_gip
from apps.notifications.services import notify_user
from apps.projects.permissions import ensure_project_member

logger = logging.getLogger(__name__)


def platform_section(task):
    """Vazifaning platformadagi bo'limi (loyiha → obyekt → fan). Pult vazifalarida
    ``Task.section`` bo'sh, bo'lim Pult «Состав»ida (TaskWorkflow.section → PlanRow) turadi:
    PlanRow platformaga ``source_key`` bilan bog'langan («sod:» — obyektdagi fan,
    «so:» — obyekt). Topilgan bo'lim vazifaga ham yoziladi (keyingi safar tayyor)."""
    from apps.accounts.models import Discipline
    from apps.projects.models import Section, SubObject, SubObjectDiscipline
    from apps.pult.models import PlanRow
    from apps.pult.plan import canonical_code, latin_code

    if task.section_id:
        return task.section
    wf = getattr(task, "workflow", None)
    row = PlanRow.objects.filter(pk=wf.section, project=task.project).first() if wf and wf.section else None
    if row is None:
        return None
    sub_object, discipline = None, None
    if row.source_key.startswith("sod:"):
        link = SubObjectDiscipline.objects.filter(pk=row.source_key[4:]).select_related("sub_object", "discipline").first()
        if link is not None:
            sub_object, discipline = link.sub_object, link.discipline
    if discipline is None:
        # Bitta fan ikki yozilishda bo'lishi mumkin («AR» / «АР») — loyihada ishlatilganini afzal ko'ramiz.
        key = latin_code(row.code)
        same = [d for d in Discipline.objects.all() if key and latin_code(d.code) == key]
        used = set(Section.objects.filter(project=task.project, discipline__in=same).values_list("discipline_id", flat=True))
        used |= set(SubObjectDiscipline.objects.filter(sub_object__project=task.project, discipline__in=same)
                    .values_list("discipline_id", flat=True))
        discipline = (next((d for d in same if d.pk in used), None)
                      or Discipline.objects.filter(code__iexact=canonical_code(row.code)).first()
                      or (same[0] if same else None))
    if discipline is None:
        return None
    if sub_object is None and row.wbs:
        parents = PlanRow.objects.filter(project=task.project, kind="Объект").exclude(source_key="")
        for obj in sorted(parents, key=lambda r: -len(r.wbs)):
            if obj.wbs and row.wbs.startswith(obj.wbs + ".") and obj.source_key.startswith("so:"):
                sub_object = SubObject.objects.filter(pk=obj.source_key[3:], project=task.project).first()
                break
    section = Section.objects.filter(project=task.project, sub_object=sub_object, discipline=discipline).first()
    if section is None:
        section = Section.objects.create(
            project=task.project, sub_object=sub_object, discipline=discipline,
            name=f"{discipline.code} — {sub_object.name}" if sub_object else f"{discipline.code} — {row.name}"[:255],
        )
    type(task).objects.filter(pk=task.pk).update(section=section)
    task.section = section
    return section


def mirror_upload_to_documents(task, upload, user):
    """Vazifaga yuklangan fayl «Документы»da ham ko'rinsin: shu loyiha va bo'lim
    (fan) hujjati bo'ladi. Shu nomli fayl bo'lsa — uning yangi reviziyasi (oddiy
    yuklash kabi, archivist.find_same_file). Kompaniyaning ichki loyihasidagi
    (kadrlar, xo'jalik) vazifalar hujjatlarga tushmaydi.

    Fayl alohida nusxa bo'lib saqlanadi: Drive'ga tushgach lokal nusxa
    o'chirilishi mumkin (GOOGLE_DRIVE_DELETE_LOCAL) — vazifa ilovasi saqlanib qoladi."""
    from apps.documents.archivist import add_revision, find_same_file
    from apps.documents.naming import standardize
    from apps.pult.models import PultSettings

    if not upload or task.project_id == PultSettings.load().internal_project_id:
        return None
    try:
        platform_section(task)
        upload.seek(0)
        same = find_same_file(task.project, task.section, upload.name)
        with transaction.atomic():
            renamed = standardize(upload, task.section, same)
            if same is not None:
                version = add_revision(same, renamed, user)
                AuditLog.log(obj=same, action="new_version", user=user, details={"version": version.version_number, "task": str(task.pk)})
                return same
            document = Document(
                name=upload.name[:255], project=task.project, section=task.section, uploaded_by=user,
                file=renamed, file_size=upload.size, mime_type=getattr(upload, "content_type", "") or "",
                source_name=upload.name[:255],
            )
            document.save()
            DocumentVersion.objects.create(
                document=document, version_number=document.version, file=document.file,
                file_size=document.file_size, uploaded_by=user,
            )
            AuditLog.log(obj=document, action="uploaded", user=user, details={"task": str(task.pk)})
            return document
    except Exception:  # noqa: BLE001 — hujjat nusxasi bo'lmasa ham vazifa ilovasi saqlanadi
        logger.exception("Task %s: attachment was not mirrored to documents", task.pk)
        return None


def resolve_approver(task):
    """Who signs the task off: the GIP attached to the project, falling back to
    the GIP of the task's own object when the project has none."""
    approver = resolve_project_gip(task.project)
    if approver is not None:
        return approver
    sub_object = task.section.sub_object if task.section_id else None
    return resolve_gip_reviewer(sub_object, task.project)


def submit_task_for_approval(task, actor):
    """Send a checked task to the project's GIP for sign-off: creates (or
    refreshes) the linked Document plus a pending ApprovalStage, so it shows up
    in the Approvals 'awaiting approval' list. The task only becomes approved
    once the GIP actually approves it there.

    Returns the Document, or None when the project has no GIP to send it to."""
    approver = resolve_approver(task)
    if approver is None:
        return None

    # Vazifa fayli allaqachon «Документы»da bo'lsa (mirror_upload_to_documents) — o'sha hujjat
    # tasdiqlashga ketadi, dublikat yaratilmaydi.
    latest = task.attachments.first()
    if latest and not Document.objects.filter(source_task=task).exists():
        mirrored = (
            Document.objects.filter(Q(original_name__iexact=latest.filename) | Q(source_name__iexact=latest.filename),
                                    project=task.project, section=task.section, source_task__isnull=True)
            .order_by("-updated_at").first()
        )
        if mirrored is not None:
            mirrored.source_task = task
            mirrored.save(update_fields=["source_task", "updated_at"])

    document, created = Document.objects.get_or_create(
        source_task=task,
        defaults={
            "name": task.title, "project": task.project, "section": task.section,
            "uploaded_by": task.assignee or actor, "status": DocumentStatus.REVIEW,
        },
    )
    if not created:
        document.status = DocumentStatus.REVIEW
        document.section = task.section
        document.save(update_fields=["status", "section", "updated_at"])

    attachment = task.attachments.first()  # TaskAttachment.Meta.ordering = ["-created_at"]
    if attachment:
        document.file = attachment.file
        document.file_size = attachment.file_size
        document.mime_type = attachment.mime_type or ""
        document.save(update_fields=["file", "file_size", "mime_type", "updated_at"])

    discipline = task.section.discipline.code if task.section_id else task.project.name
    stage_order = document.approval_stages.count() + 1
    ApprovalStage.objects.create(
        document=document, stage_order=stage_order,
        stage_name=f"{discipline} → GIP", reviewer=approver,
    )
    ensure_project_member(task.project, approver)
    notify_user(
        approver, "approval", _("New document to review"),
        _("%(doc)s needs your review.") % {"doc": document.name},
        link=f"/documents/{document.pk}/",
    )
    AuditLog.log(obj=document, action="uploaded", user=actor)
    return document
