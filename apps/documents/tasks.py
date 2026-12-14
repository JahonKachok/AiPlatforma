import logging

from celery import shared_task
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)


@shared_task
def send_documents_to_telegram(sender_id, recipient_id, document_ids):
    """Tanlangan hujjatlarni oluvchining Telegram'iga yuboradi: bitta fayl —
    o'zi, bir nechta — ZIP. Yuboruvchi ko'ra olmaydigan hujjatlar tushib
    qoladi (ko'rinish qoidasi vazifa ichida qayta tekshiriladi)."""
    from apps.accounts.models import User
    from apps.notifications.models import NotificationType
    from apps.notifications.services import notify_user
    from apps.projects.permissions import visible_projects_for
    from apps.telegram_bot.services import send_document

    from .archivist import open_file
    from .models import AuditLog, Document
    from .services import TELEGRAM_FILE_LIMIT, build_zip, file_basename, zip_filename

    sender = User.objects.filter(pk=sender_id).first()
    recipient = User.objects.filter(pk=recipient_id, is_active=True).first()
    if sender is None or recipient is None or not recipient.telegram_chat_id:
        return False
    documents = list(
        Document.objects.filter(pk__in=document_ids, project__in=visible_projects_for(sender))
        .exclude(file="").exclude(file__isnull=True)
        .select_related("project", "section__sub_object__parent", "section__discipline")
    )
    if not documents:
        return False

    def fail(reason):
        notify_user(sender, NotificationType.DOCUMENT, _("Files were not sent to Telegram"), reason)
        return False

    caption = _("From %(sender)s: %(count)s file(s)") % {"sender": sender.get_short_name(), "count": len(documents)}
    if len(documents) == 1:
        document = documents[0]
        if document.file_size > TELEGRAM_FILE_LIMIT:
            return fail(_("The file is larger than 50 MB, Telegram does not accept it. Download it from the platform."))
        try:
            handle = open_file(document)
        except FileNotFoundError:
            return fail(_("The file was not found in storage."))
        with handle:
            ok = send_document(recipient.telegram_chat_id, handle, file_basename(document), f"{caption}\n{document.name}")
        sent = documents
    else:
        archive, sent = build_zip(documents)
        with archive:
            archive.seek(0, 2)
            size = archive.tell()
            archive.seek(0)
            if size > TELEGRAM_FILE_LIMIT:
                return fail(_("The ZIP archive is larger than 50 MB, Telegram does not accept it. Download the ZIP from the platform."))
            ok = send_document(recipient.telegram_chat_id, archive, zip_filename(sent), caption)
    if not ok:
        return fail(_("Telegram did not accept the file. Check that the recipient has not blocked the bot."))
    for document in sent:
        AuditLog.log(obj=document, action="sent_telegram", user=sender, details={"to": str(recipient.pk)})
    return True


@shared_task
def sync_version_to_drive(version_id):
    """Arxivarius: bitta reviziyani Google Drive'ga yuklaydi."""
    from .archivist import sync_version
    from .models import DocumentVersion

    version = DocumentVersion.objects.select_related(
        "document__project", "document__section__sub_object__parent", "document__section__discipline",
    ).filter(pk=version_id).first()
    if not version or not sync_version(version):
        return False
    from .mdr import sync_revision
    version.refresh_from_db()
    sync_revision(version)
    return True


@shared_task
def sync_pending_to_drive(limit=200):
    """Drive'ga tushmagan (yoki xato bergan) reviziyalarni qayta yuklaydi —
    Drive ulanmasdan oldin yuklanganlar va vaqtincha xatolar uchun."""
    from . import drive
    from .archivist import sync_version
    from .models import DocumentVersion, DriveStatus

    if not drive.is_configured():
        return 0
    pending = (
        DocumentVersion.objects.exclude(drive_status=DriveStatus.SYNCED).exclude(file="")
        .select_related("document__project", "document__section__sub_object__parent", "document__section__discipline")
        .order_by("document_id", "revision")[:limit]
    )
    count = sum(1 for version in pending if sync_version(version))
    from .mdr import sync_revision
    for version in DocumentVersion.objects.filter(mdr_state="pending", drive_status=DriveStatus.SYNCED).order_by("created_at")[:limit]:
        sync_revision(version)
    return count


@shared_task
def create_project_folders(project_id):
    """Yangi loyiha uchun Drive'da dastlabki ma'lumotlar papkalarini ochadi."""
    import requests

    from apps.projects.models import Project

    from . import drive
    from .archivist import ensure_source_folders

    project = Project.objects.filter(pk=project_id).first()
    if project is None or not drive.is_configured():
        return False
    try:
        ensure_source_folders(project)
    except (drive.DriveError, requests.RequestException):
        # pull_from_drive keyingi ishga tushishida qayta urinadi.
        logger.exception("Drive folders for project %s failed", project_id)
        return False
    return True


@shared_task
def pull_from_drive():
    """Faol loyihalarning Drive papkalarini ochadi va yangi fayllarini platformaga oladi."""
    import requests

    from apps.projects.models import Project

    from . import drive
    from .archivist import forget_project_folders, pull_source_files

    if not drive.is_configured():
        return 0
    count = 0
    for project in Project.objects.filter(status=Project.Status.ACTIVE).select_related("created_by"):
        try:
            count += pull_source_files(project)
        except (drive.DriveError, requests.RequestException):
            logger.exception("Drive pull for project %s failed", project.pk)
            forget_project_folders(project)
    return count


@shared_task
def trash_drive_files(file_ids):
    """Platformada o'chirilgan hujjatlarning Drive nusxalarini savatga tashlaydi."""
    import requests

    from . import drive

    if not drive.is_configured():
        return 0
    count = 0
    for file_id in file_ids:
        try:
            drive.trash(file_id)
            count += 1
        except (drive.DriveError, requests.RequestException):
            logger.warning("Drive trash failed for %s", file_id)
    return count


@shared_task
def pull_project_from_drive(project_id):
    """Bitta loyiha: Drive papkalariga qo'lda tashlangan yangi fayllarni oladi."""
    import requests

    from apps.projects.models import Project

    from . import drive
    from .archivist import forget_project_folders, pull_source_files

    project = Project.objects.filter(pk=project_id).select_related("created_by").first()
    if project is None or not drive.is_configured():
        return 0
    try:
        return pull_source_files(project)
    except (drive.DriveError, requests.RequestException):
        logger.exception("Drive pull for project %s failed", project_id)
        forget_project_folders(project)
        return 0
