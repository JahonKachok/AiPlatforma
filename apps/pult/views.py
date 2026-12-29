import json
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from . import finance, inquiries, plan, services
from .nav import SECTIONS, allowed_pages, section_url_name
from .payload import build_payload
from .services import PultError, pult_role


@login_required
def pult_section(request, section):
    """Pult'ning bitta bo'limi o'z menyusi ichida: tablar + Pult iframe'da
    (uning CSS'i platformaga aralashmaydi)."""
    if section not in allowed_pages(request.user):
        raise PermissionDenied
    group, _route, label = SECTIONS[section]
    return render(request, "pult/section.html", {"section": section, "group": group, "label": label})


@xframe_options_sameorigin
@login_required
def pult_app(request):
    # Iframe ichidan boshqa bo'limga o'tish (masalan «Все задачи» tugmasi)
    # butun sahifani o'sha bo'lim menyusiga olib boradi.
    links = {s: reverse(f"pult:{section_url_name(s)}") for s in SECTIONS}
    # «Канбан» endi «Задачи» doskasida
    links["kanban"] = reverse("tasks:board") + "?kind=project"
    # «Договоры → Изменить»: shtatdagi xodimning oyligi «Финансы → Зарплаты»da
    links["payroll"] = reverse("finance:home") + "?tab=payroll"
    return render(request, "pult/app.html", {"links": links})


def api(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"ok": False, "error": "Войдите в систему."}, status=401)
        if pult_role(request.user) is None:
            return JsonResponse({"ok": False, "error": "Нет доступа к Пульту."}, status=403)
        try:
            # Fayl yuklash (multipart) — maydonlar request.POST/FILES'da.
            is_json = request.method == "POST" and request.content_type != "multipart/form-data"
            body = json.loads(request.body or b"{}") if is_json else {}
        except ValueError:
            return JsonResponse({"ok": False, "error": "Неверный запрос."}, status=400)
        if not isinstance(body, dict):
            return JsonResponse({"ok": False, "error": "Неверный запрос."}, status=400)
        try:
            return JsonResponse({"ok": True, **(view(request, body, *args, **kwargs) or {})})
        except PultError as e:
            return JsonResponse({"ok": False, "error": e.message}, status=e.status)
    return wrapper


@never_cache
@require_GET
@api
def api_data(request, body):
    return build_payload(request.user)


@require_POST
@api
def api_create(request, body):
    upload = request.FILES.get("file")
    if request.content_type == "multipart/form-data":
        try:
            body = json.loads(request.POST.get("task_data", ""))
        except ValueError:
            raise PultError("Некорректные данные задачи.")
        if not isinstance(body, dict):
            raise PultError("Некорректные данные задачи.")
    if upload:
        from apps.tasks.forms import TaskAttachmentForm
        form = TaskAttachmentForm({}, {"file": upload})
        if not form.is_valid():
            raise PultError(str(form.errors.as_text()))
    _task, wf = services.create_task(request.user, body)
    if upload:
        from apps.tasks.views import _save_attachment
        _save_attachment(request, _task, upload)
    return {"id": wf.number}


@require_POST
@api
def api_edit(request, body, number):
    services.edit_task(request.user, number, body)
    return {"id": number}


@require_POST
@api
def api_action(request, body, number):
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    params["expect_status"] = body.get("expect_status")
    _task, wf = services.run_action(request.user, number, str(body.get("action") or ""), params)
    return {"id": number, "status": wf.status}


@require_POST
@api
def api_delete(request, body, number):
    services.delete_task(request.user, number)
    return {"id": number}


def api_plan(request, *args, **kwargs):
    return _api_plan_get(request) if request.method == "GET" else _api_plan_save(request)


@require_GET
@api
def _api_plan_get(request, body):
    return plan.plan_state(request.user)


@require_POST
@api
def _api_plan_save(request, body):
    return {"changed": plan.save_plan(request.user, body.get("rows"), body.get("version"))}


@require_POST
@api
def api_sync(request, body):
    return {"counts": plan.apply_sync(request.user, body, finance.can_finance(request.user))}


@require_POST
@api
def api_plan_import(request, body):
    return {"added": plan.import_platform_objects(request.user, body.get("project"))}


@require_POST
@api
def api_discipline(request, body):
    plan.add_discipline(request.user, body)
    return {}


@require_POST
@api
def api_comp_template(request, body):
    tpl = plan.save_comp_template(request.user, body)
    return {"id": tpl.pk if tpl else None, "compTemplates": plan.comp_templates_json()}


@require_POST
@api
def api_cipher(request, body):
    plan.save_cipher(request.user, body)
    return {}


@require_POST
@api
def api_operations(request, body):
    return {"ids": finance.create_operations(request.user, body.get("rows"))}


@require_POST
@api
def api_report(request, body):
    items = body.get("items") if isinstance(body.get("items"), list) else []
    count = services.send_report(request.user, items, str(body.get("note") or "").strip())
    return {"count": count}


# ---------------------------------------------------------------- «Запросы»

@require_POST
@api
def api_request_save(request, body):
    req = inquiries.save_request(request.user, body)
    return {"no": req.number, "version": req.version}


@require_POST
@api
def api_composition(request, body, number):
    from apps.ai_agents.composition import review
    return review(request.user, number, body)


@require_POST
@api
def api_tkp_draft(request, body, number):
    from apps.ai_agents.tkp import draft

    return {"draft": draft(request.user, number, use_ai=body.get("use_ai") is True)}


@require_POST
@api
def api_offer_save(request, body, number):
    offer = inquiries.save_offer(request.user, number, body)
    return {"id": offer.pk, "ver": offer.version, "version": offer.request.version}


@never_cache
@require_GET
@api
def api_offer(request, body, pk):
    return inquiries.offer_data(request.user, pk)


@require_POST
@api
def api_request_import(request, body):
    return {"counts": inquiries.import_workbook(request.user, request.FILES.get("file"))}


@never_cache
@require_POST
@api
def api_seal(request, body):
    return inquiries.seal_images(request.user, body.get("doc"))


@require_POST
@api
def api_seal_upload(request, body):
    return {"saved": inquiries.save_seal(request.user, request.FILES)}
