from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import content_disposition_header, url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.static import serve

from apps.accounts.models import User
from apps.documents.models import ApprovalStage, AuditLog, Document
from apps.projects.models import Project
from apps.projects.permissions import visible_projects_for
from apps.tasks.models import Task

DASHBOARD_ACTIVITY = 8


def _visible_audit_log(user, projects):
    """Activity is scoped the same way everything else is.

    AuditLog rows point at a Project, Task or Document through a generic
    foreign key, so the only way to filter them is by (content_type, object_id)
    against the ids the user may see. Without this the dashboard listed every
    action in the system, including on projects the user has no access to.
    """
    # Admins and managers may see every project anyway, so skip building id
    # lists for them — that is also the case where the lists would be largest.
    if user.is_superuser or user.role in (User.Role.ADMIN, User.Role.MANAGER):
        return AuditLog.objects.select_related("user")

    project_ids = list(projects.values_list("pk", flat=True))
    if not project_ids:
        return AuditLog.objects.none()

    task_ids = Task.objects.filter(project_id__in=project_ids).values_list("pk", flat=True)
    document_ids = Document.objects.filter(project_id__in=project_ids).values_list("pk", flat=True)

    scopes = [
        (ContentType.objects.get_for_model(Project), [str(pk) for pk in project_ids]),
        (ContentType.objects.get_for_model(Task), [str(pk) for pk in task_ids]),
        (ContentType.objects.get_for_model(Document), [str(pk) for pk in document_ids]),
    ]
    condition = Q(pk__in=[])
    for content_type, ids in scopes:
        if ids:
            condition |= Q(content_type=content_type, object_id__in=ids)
    return AuditLog.objects.filter(condition).select_related("user")


def _latest_ai_report(user):
    """The AI panel is an optional module — a failure there must not take the
    whole dashboard down with it (each widget stands on its own)."""
    if not (user.is_superuser or user.role in (User.Role.ADMIN, User.Role.MANAGER)):
        return None
    try:
        from apps.ai_agents.models import AILog

        return (
            AILog.objects.filter(agent="deadline", status=AILog.Status.SUCCESS)
            .exclude(response="")
            .first()
        )
    except Exception:
        return None


def dashboard(request):
    # Kirmagan mehmon «/» da kompaniya saytini ko'radi (gastec.uz), u yerdan platformaga kiradi.
    if not request.user.is_authenticated:
        return redirect("website:home")
    user = request.user
    projects = visible_projects_for(user)
    now = timezone.now()
    ai_report = _latest_ai_report(user)

    return render(request, "core/dashboard.html", {
        "ai_report": ai_report,
        # "New" means exactly that: produced in the last 24 hours. No badge
        # is shown for an old report.
        "ai_report_is_new": bool(ai_report and ai_report.created_at >= now - timedelta(days=1)),
        "recent_activity": _visible_audit_log(user, projects)[:DASHBOARD_ACTIVITY],
    })


@login_required
def global_search(request):
    """Loyihalar, vazifalar va hujjatlar bo'ylab umumiy qidiruv."""
    query = (request.GET.get("q") or "").strip()
    projects = tasks = documents = []
    if len(query) >= 2:
        visible = visible_projects_for(request.user)
        projects = visible.filter(name__icontains=query)[:10]
        tasks = (
            Task.objects.filter(project__in=visible, title__icontains=query)
            .select_related("project")[:10]
        )
        documents = (
            Document.objects.filter(project__in=visible, name__icontains=query)
            .select_related("project")[:10]
        )
    return render(request, "core/search_results.html", {
        "query": query,
        "projects": projects,
        "tasks": tasks,
        "documents": documents,
    })


@require_POST
def set_dark_mode(request):
    value = "1" if request.POST.get("dark_mode") == "1" else "0"
    # Ochiq redirect (open redirect) bo'lmasligi uchun faqat shu saytga
    # tegishli manzillarga qaytamiz — aks holda ?next=//evil.example bilan
    # foydalanuvchini tashqi saytga uzatib yuborish mumkin edi.
    candidate = request.POST.get("next") or request.META.get("HTTP_REFERER") or "/"
    if not url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        candidate = "/"
    response = redirect(candidate)
    response.set_cookie(
        "dark_mode", value, max_age=60 * 60 * 24 * 365,
        samesite="Lax", secure=request.is_secure(),
    )
    return response


# Brauzerda o'z-o'zidan ochilishiga ruxsat berilgan turlar. Qolgan hamma narsa
# (jumladan .html va .svg — ular skript ijro eta oladi) majburan yuklab olinadi,
# shunda yuklangan fayl saytning o'z domenida XSS'ga aylanmaydi.
_INLINE_MEDIA_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def _can_access_media(user, path):
    """Fayl qaysi yozuvga tegishli ekanini topib, foydalanuvchi o'sha yozuvni
    ko'ra olishini tekshiradi.

    Faqat login talab qilish yetmasdi: fayl yo'llari taxmin qilinadigan
    (``documents/2026/01/Shartnoma.pdf``), ya'ni istalgan xodim — mijoz roli
    ham — o'zi a'zo bo'lmagan loyihalarning hujjatlarini yuklab olardi.
    """
    if path.startswith("avatars/"):
        return True
    if user.is_superuser or user.role in (User.Role.ADMIN, User.Role.MANAGER):
        return True

    from apps.documents.models import DocumentVersion
    from apps.tasks.models import TaskAttachment

    projects = visible_projects_for(user)
    return (
        Document.objects.filter(file=path, project__in=projects).exists()
        or DocumentVersion.objects.filter(file=path, document__project__in=projects).exists()
        or ApprovalStage.objects.filter(response_file=path, document__project__in=projects).exists()
        or TaskAttachment.objects.filter(file=path, task__project__in=projects).exists()
        or projects.filter(image=path).exists()
    )


@login_required
def protected_media(request, path):
    """MEDIA_ROOT'dagi fayllarni faqat ularni ko'rishga haqli foydalanuvchiga
    beradi (``_can_access_media``).

    Ilgari /media/ to'g'ridan-to'g'ri nginx (va DEBUG'da Django) orqali ochiq
    tarqatilardi — ya'ni loyiha hujjatlarini havolani bilgan har kim
    autentifikatsiyasiz yuklab olishi mumkin edi. ``django.views.static.serve``
    ``safe_join`` ishlatgani uchun ``../`` bilan katalogdan chiqib ketib
    bo'lmaydi.
    """
    # 403 emas, 404: begona fayl borligini ham oshkor qilmaymiz.
    if not _can_access_media(request.user, path):
        raise Http404
    response = serve(request, path, document_root=settings.MEDIA_ROOT)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if response.headers.get("Content-Type") not in _INLINE_MEDIA_TYPES:
        # content_disposition_header lotin bo'lmagan nomlarni (masalan
        # "Проекты/...") RFC 5987 bo'yicha kodlaydi — qo'lda yozilgan sarlavha
        # bunday nomlarda UnicodeEncodeError bilan tushib qolardi.
        response.headers["Content-Disposition"] = content_disposition_header(
            as_attachment=True, filename=path.rsplit("/", 1)[-1]
        )
    return response
