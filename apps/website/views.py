"""gastec.uz ochiq sayti: kompaniya taqdimoti va loyihalar.

Loyiha saytda faqat «Показывать на сайте» belgilangan bo'lsa ko'rinadi.
Holat (bosqich, bajarilish, muddat) faqat platformaga kirgan va shu loyihani
ko'rishga haqli foydalanuvchiga (masalan, loyihaga qo'shilgan Заказчик) chiqadi.
"""
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render

from apps.accounts.models import Discipline
from apps.projects.models import Project
from apps.projects.permissions import visible_projects_for

from .models import SiteContent

CLOSED = (Project.Status.CANCELLED,)


def _public_projects():
    return Project.objects.filter(show_on_site=True).exclude(status__in=CLOSED).order_by("-created_at")


def _status_for(user, project):
    """Kirgan va loyihani ko'ra oladigan foydalanuvchi uchun holat; aks holda None."""
    if not user.is_authenticated or not visible_projects_for(user).filter(pk=project.pk).exists():
        return None
    from apps.pult.plan import schedule_summary

    return {"schedule": schedule_summary(project)}


def home(request):
    content = SiteContent.load()
    services = content.service_list() or [
        f"{d.code} — {d.name}" for d in Discipline.objects.order_by("code")[:24]
    ]
    my_projects = []
    if request.user.is_authenticated:
        my_projects = list(visible_projects_for(request.user).exclude(status__in=CLOSED).order_by("name")[:12])
    return render(request, "website/home.html", {
        "content": content,
        "services": services,
        "projects": _public_projects()[:12],
        "my_projects": my_projects,
    })


def project_page(request, pk):
    project = get_object_or_404(Project, pk=pk)
    status = _status_for(request.user, project)
    if not project.show_on_site and status is None:
        raise Http404
    return render(request, "website/project.html", {
        "content": SiteContent.load(), "project": project, "status": status,
    })


def project_image(request, pk):
    """Saytdagi loyiha rasmi: media himoyalangan (protected_media), shuning uchun
    faqat saytga chiqarilgan loyihaning muqovasi ochiq beriladi."""
    project = get_object_or_404(Project.objects.filter(Q(show_on_site=True)), pk=pk)
    if not project.image:
        raise Http404
    try:
        return FileResponse(project.image.open("rb"))
    except FileNotFoundError:
        raise Http404
