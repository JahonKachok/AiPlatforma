"""Yutilgan TKP asosida loyiha tarkibi va tasdiqlanadigan bazaviy reja."""
from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.accounts.models import Discipline, User, can_confirm
from apps.pult import inquiries, plan
from apps.pult.models import CipherRule, CommercialRequest, PlanRow, PultSettings
from apps.pult.services import CLOSED, PultError, WorkCalendar

from . import journal
from .tkp import _scope


def _workday(cal, day):
    while not cal.is_work(day):
        day += timedelta(days=1)
    return day


def _staff():
    eligible = User.objects.filter(is_active=True, role=User.Role.DESIGNER).exclude(full_name="")
    candidates = eligible.prefetch_related("disciplines").annotate(
        load=Count("assigned_tasks", filter=~Q(assigned_tasks__workflow__status__in=CLOSED))
    ).order_by("load", "full_name", "pk")
    return list(candidates)


def _match(item, disciplines):
    for label in (item.get("text"), item.get("group")):
        label = str(label or "").strip().casefold()
        matches = [d for d in disciplines if label in (d.code.casefold(), d.name.casefold())]
        if len(matches) == 1:
            return matches[0]
    return None


def proposal(req, choices=None):
    if req.status != CommercialRequest.Status.WON:
        raise PultError("Нужен выигранный запрос с ТКП.")
    offer = req.offers.first()
    items = _scope(offer) if offer else []
    if not items or len(items) > 100:
        raise PultError("Проверьте состав ТКП. Нужно от 1 до 100 выбранных работ.")
    if choices is not None and (not isinstance(choices, list) or len(choices) != len(items)):
        raise PultError("Проверьте число разделов.")
    cal = WorkCalendar()
    project = req.project
    first = max(timezone.localdate(), project.start_date) if project and project.start_date else timezone.localdate()
    start = _workday(cal, first)
    people = _staff()
    counts = Counter(User.objects.filter(is_active=True).values_list("full_name", flat=True))
    eligible = {p.full_name: p for p in people if counts[p.full_name] == 1 and p.full_name.strip() == p.full_name}
    loads = {name: p.load for name, p in eligible.items()}
    skills = {name: {d.pk for d in p.disciplines.all()} for name, p in eligible.items()}
    disciplines = list(Discipline.objects.select_related("pult_config"))
    by_code = {d.code: d for d in disciplines}
    rule = CipherRule.objects.filter(project=project).first() if project else None
    top = plan._wbs_top(PlanRow.objects.filter(project=project)) + 1 if project else 1
    obj_code = f"BL{top:02d}"
    codes = Counter()
    rows = []
    finish = None
    groups = offer.data.get("groups")
    groups = groups if isinstance(groups, dict) else {}
    group_starts = {}
    for i, item in enumerate(items):
        choice = choices[i] if choices is not None else {}
        if not isinstance(choice, dict):
            raise PultError("Проверьте разделы проекта.")
        disc = _match(item, disciplines)
        if "code" in choice:
            disc = by_code.get(str(choice["code"]))
        code = disc.code if disc else ""
        cfg = getattr(disc, "pult_config", None)
        group = str(item.get("group") or "")
        grouped = bool(group and groups.get(group) and not item.get("days"))
        default_days = groups[group] if grouped else (item.get("days") or (cfg.duration if cfg else 10))
        days = inquiries._number(choice.get("days", default_days))
        if not days or not days.is_integer() or not 1 <= days <= 3650:
            raise PultError("Укажите длительность от 1 до 3650 рабочих дней.")
        names = [name for name, ids in skills.items() if disc and disc.pk in ids]
        owner = min(names, key=loads.get, default="")
        if choice.get("owner"):
            owner = str(choice["owner"] or "")
            if owner not in names:
                raise PultError("Выберите исполнителя соответствующей дисциплины.")
        if owner:
            loads[owner] += 1
        if grouped and group in group_starts:
            section_start = group_starts[group]
        else:
            if finish and not item.get("par"):
                start = _workday(cal, finish + timedelta(days=1))
            section_start = start
            if grouped:
                group_starts[group] = start
        end = section_start
        for _ in range(int(days) - 1):
            end = _workday(cal, end + timedelta(days=1))
        finish = max(end, finish or end)
        doc = ""
        if rule and rule.client and code:
            latin = (cfg.latin_code if cfg else "") or plan.latin_code(code)
            if latin:
                codes[latin] += 1
                doc = f"{rule}_{obj_code}_{latin}_{codes[latin]:0{min(8, rule.digits)}d}"
        rows.append({"name": str(item.get("text") or "")[:500], "group": str(item.get("group") or ""),
                     "code": code, "owner": owner, "days": int(days), "start": section_start.isoformat(),
                     "finish": end.isoformat(), "doc": doc, "wbs": f"{top}.{i + 1}"})
    return {"rows": rows, "version": req.version, "offer": offer.pk, "object": req.title or req.short or req.number,
            "project": project.name if project else "", "objectCode": obj_code, "wbs": str(top),
            "people": [{"name": name, "load": p.load, "codes": [d.code for d in p.disciplines.all()]}
                       for name, p in eligible.items()], "disciplines": list(by_code)}


@transaction.atomic
def review(user, number, body):
    inquiries.require_requests(user)
    if not can_confirm(user):
        raise PultError("Утверждение доступно администратору.", 403)
    req = inquiries._locked(number)
    if not req.project_id:
        raise PultError("Укажите проект в запросе и сохраните карточку.")
    project = plan._manager_project(user, req.project.name)
    if project.pk != req.project_id:
        raise PultError("Проверьте проект запроса.")
    marker = f"Состав утверждён · {req.number} · "
    if req.log.filter(text__startswith=marker).exists():
        raise PultError("Состав уже передан диспетчеру.", 409)
    if body.get("approve") is not True:
        return proposal(req, body.get("choices"))
    PultSettings.objects.select_for_update().get(pk=PultSettings.load().pk)
    data = proposal(req, body.get("choices"))
    expected = ("rows", "offer", "version", "project", "object", "objectCode")
    if not isinstance(body.get("choices"), list) or any(data[k] != body.get(k) for k in expected):
        raise PultError("Предложение изменилось. Проверьте обновлённый график.", 409)
    rows = data["rows"]
    if any(not r["owner"] or not r["code"] or not r["name"] for r in rows):
        raise PultError("Укажите дисциплины, названия разделов и исполнителей.")
    next_id = (PlanRow.objects.aggregate(m=Max("id"))["m"] or 0) + 1
    PlanRow.objects.create(id=next_id, project=project, wbs=data["wbs"], name=data["object"][:500],
                           kind="Объект", code=data["objectCode"], in_plan="Да", client="Да",
                           calc_start=rows[0]["start"], calc_finish=max(r["finish"] for r in rows))
    operations = {"project": project.name, "taskNew": [], "sec": []}
    for index, row in enumerate(rows, 1):
        pk = next_id + index
        PlanRow.objects.create(
            id=pk, project=project, wbs=row["wbs"], kind="Раздел", code=row["code"], name=row["name"],
            owner=row["owner"], dur=row["days"], snet=row["start"], in_plan="Да", client="Да",
            calc_start=row["start"], calc_finish=row["finish"], base_start=row["start"], base_finish=row["finish"],
            doc=row["doc"], comment=f"{req.number} · {row['group']}",
        )
        operations["taskNew"].append({"section": pk, "assignee": row["owner"], "task": row["name"],
                                      "id": pk, "days": row["days"], "comment": row["doc"]})
        operations["sec"].append([pk, {"task": pk}])
    plan.sync_objects_to_platform({project.pk})
    counts = plan.apply_sync(user, operations, False)
    req.version += 1
    req.updated_by = user
    req.save(update_fields=["version", "updated_by", "updated_at"])
    inquiries._log(req, marker + f"{len(rows)} разделов", user.full_name)
    journal.record(user, "composition", "baseline", f"{number} · {project.name} · {len(rows)}")
    return counts
