"""Telegram'dan hujjat qabul qilish: loyiha, obyekt va intizom MAJBURIY.

Zanjir (AI qaroriga bog'liq emas, tartib kodda qat'iy belgilangan):
1. Fayl standart nom bilan (naming.py) platformaga yangi hujjat yoki
   tanlangan hujjatning keyingi reviziyasi bo'lib tushadi.
2. DWG bo'lsa — Shtampchi: ishchi kompyuter shtampni to'ldiradi va PDF chiqaradi
   (WorkerJob, then=STAMP_REVISION).
3. Reviziyachi: shtamplangan fayl o'sha reviziyaning o'ziga yoziladi, Drive'ga
   yuboriladi va ijrochiga qaytariladi (apps/worker/services.py).
Boshqa turdagi fayllarda shtamp bosqichi yo'q — bot faylni darhol qaytaradi.
"""
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction

from apps.accounts.models import Discipline
from apps.core.runtime_config import get_config
from apps.core.validators import AllowedExtensionsValidator
from apps.projects.models import Section, SubObject, SubObjectDiscipline
from apps.projects.permissions import can_edit_project, visible_projects_for

from .archivist import add_revision
from .models import AuditLog, Document, DocumentVersion
from .naming import standardize
from .services import file_basename

MAX_CHOICES = 90  # Telegram bitta xabarda 100 tagacha tugma qabul qiladi
MAX_REVISIONS = 10


class IntakeError(Exception):
    """Tanlov yaroqsiz: ruxsat yo'q, eskirgan yoki soxtalashtirilgan callback."""


@dataclass
class Saved:
    document: Document
    version: DocumentVersion
    named: bool  # fayl nomi standartga keltirildi
    stamping: bool  # Shtampchi navbatida
    online: bool = True


def _assigned(objects):
    """{(obyekt, intizom)} — obyektga biriktirilgan intizomlar (saytdagi yuklash bilan bir xil)."""
    return {pair for model in (Section, SubObjectDiscipline)
            for pair in model.objects.filter(sub_object__in=objects).values_list("sub_object_id", "discipline_id")}


def _get(queryset, pk):
    try:
        found = queryset.filter(pk=pk).first()
    except (ValidationError, ValueError):  # UUID bo'lmagan qiymat
        found = None
    if found is None:
        raise IntakeError
    return found


def get_project(user, project_id):
    return _get(visible_projects_for(user), project_id)


def object_choices(user, project_id):
    """[(id, nom)] — intizomi bor obyektlar (pod-obyekt «Obyekt / Pod» ko'rinishida)."""
    objects = list(SubObject.objects.filter(project=get_project(user, project_id)).select_related("parent"))
    ready = {obj for obj, _discipline in _assigned(objects)}
    rows = [(str(o.pk), f"{o.parent.name} / {o.name}" if o.parent_id else o.name) for o in objects if o.pk in ready]
    return sorted(rows, key=lambda r: r[1].casefold())[:MAX_CHOICES]


def discipline_choices(user, project_id, object_id):
    obj = _get(SubObject.objects.filter(project=get_project(user, project_id)), object_id)
    ids = {discipline for _obj, discipline in _assigned([obj])}
    return [(str(d.pk), f"{d.code} — {d.name}") for d in Discipline.objects.filter(pk__in=ids).order_by("code")][:MAX_CHOICES]


def get_section(obj, discipline):
    section = Section.objects.filter(project=obj.project, sub_object=obj, discipline=discipline).first()
    return section or Section.objects.create(project=obj.project, sub_object=obj, discipline=discipline,
                                             name=f"{discipline.code} — {obj.name}"[:255])


def _resolve(user, project_id, object_id, discipline_id):
    project = get_project(user, project_id)
    obj = _get(SubObject.objects.filter(project=project), object_id)
    discipline = _get(Discipline.objects.all(), discipline_id)
    if (obj.pk, discipline.pk) not in _assigned([obj]):
        raise IntakeError
    return project, obj, discipline


def _revisable(user, project, obj, discipline, filename):
    documents = Document.objects.filter(
        project=project, section__sub_object=obj, section__discipline=discipline,
    ).exclude(file="").exclude(file__isnull=True).order_by("-updated_at")
    if not can_edit_project(user, project):
        documents = documents.filter(uploaded_by=user)
    ext = "." + filename.rpartition(".")[2].lower()
    return [d for d in documents if file_basename(d).lower().endswith(ext)]


def revision_choices(user, project_id, object_id, discipline_id, filename):
    """[(id, nom)] — fayl shu hujjatlardan birining yangi reviziyasi bo'lishi mumkin."""
    found = _revisable(user, *_resolve(user, project_id, object_id, discipline_id), filename)[:MAX_REVISIONS]
    return [(str(d.pk), f"{file_basename(d).partition(' ')[0]} · {d.name}") for d in found]


@transaction.atomic
def save(user, project_id, object_id, discipline_id, *, filename, caption, data, mime_type="", revise=None):
    """Faylni saqlaydi va DWG bo'lsa Shtampchiga beradi -> Saved."""
    from apps.ai_agents import journal
    from apps.worker.models import JobKind
    from apps.worker.services import STAMP_REVISION, accepts, create_job, online_kinds

    project, obj, discipline = _resolve(user, project_id, object_id, discipline_id)
    upload = ContentFile(bytes(data), name=filename)
    try:
        # Saytdagi yuklash bilan bir xil oq ro'yxat (.html/.svg va h.k. yo'q).
        AllowedExtensionsValidator()(upload)
    except ValidationError as exc:
        raise IntakeError from exc
    document = None
    if revise:
        document = next((d for d in _revisable(user, project, obj, discipline, filename) if str(d.pk) == revise), None)
        if document is None:
            raise IntakeError
    section = document.section if document else get_section(obj, discipline)
    renamed = standardize(upload, section, document)
    named = renamed is not upload
    renamed.content_type = mime_type
    if document is not None:
        version = add_revision(document, renamed, user, notes=caption[:1000])
        Document.objects.filter(pk=document.pk).update(source_name=filename[:255])
    else:
        document = Document.objects.create(
            name=caption[:255], doc_type="telegram", project=project, section=section, uploaded_by=user,
            file=renamed, file_size=len(data), mime_type=mime_type[:100], source_name=filename[:255],
        )
        version = DocumentVersion.objects.create(
            document=document, version_number=document.version, file=document.file.name,
            file_size=document.file_size, uploaded_by=user,
        )
    AuditLog.log(obj=document, action="uploaded" if version.revision == 1 else "new_version", user=user,
                 details={"source": "telegram", "file": filename, "version": version.version_number})
    stamping = accepts(JobKind.DWG_PRINT, version.original_name) and bool(get_config("WORKER_TOKEN"))
    if stamping:
        job = create_job(JobKind.DWG_PRINT, document, user, then=STAMP_REVISION, params={
            "cipher": version.original_name.partition(" ")[0] if named else "", "title": document.name,
        })
        journal.record(user, "printer", "stamp", f"🖨 {project.name}: {version.original_name}",
                       {"kind": "jobs", "jobs": [str(job.pk)]})
    journal.record(user, "revisor", "revision", f"🔢 {version.original_name}: rev {version.revision}")
    return Saved(document, version, named, stamping, JobKind.DWG_PRINT in online_kinds() if stamping else True)
