import logging

from django.utils.translation import gettext_lazy as _

from apps.documents.models import ApprovalStage, AuditLog, Document, DocumentStatus, DocumentVersion
from apps.documents.services import resolve_gip_reviewer, resolve_project_gip
from apps.notifications.services import notify_user
from apps.projects.permissions import ensure_project_member

logger = logging.getLogger(__name__)


def mirror_upload_to_documents(task, upload, user):
    """Vazifaga yuklangan fayl «Документы»da ham ko'rinsin: shu loyiha va bo'lim
    (fan) hujjati bo'ladi. Shu nomli fayl bo'lsa — uning yangi reviziyasi (oddiy
    yuklash kabi, archivist.find_same_file). Kompaniyaning ichki loyihasidagi
    (kadrlar, xo'jalik) vazifalar hujjatlarga tushmaydi.

    Fayl alohida nusxa bo'lib saqlanadi: Drive'ga tushgach lokal nusxa
    o'chirilishi mumkin (GOOGLE_DRIVE_DELETE_LOCAL) — vazifa ilovasi saqlanib qoladi."""
    from apps.documents.archivist import add_revision, find_same_file
    from apps.pult.models import PultSettings

    if not upload or task.project_id == PultSettings.load().internal_project_id:
        return None
    try:
        same = find_same_file(task.project, task.section, upload.name)
        if same is not None:
            version = add_revision(same, upload, user)
            AuditLog.log(obj=same, action="new_version", user=user, details={"version": version.version_number, "task": str(task.pk)})
            return same
        document = Document(
            name=upload.name[:255], project=task.project, section=task.section, uploaded_by=user,
            file=upload, file_size=upload.size, mime_type=getattr(upload, "content_type", "") or "",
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
            Document.objects.filter(project=task.project, section=task.section,
                                    original_name__iexact=latest.filename, source_task__isnull=True)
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
