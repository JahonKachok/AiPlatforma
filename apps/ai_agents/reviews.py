"""Xodim va rahbarlarga faqat o'qish rejimidagi nazorat hisobotlari."""
from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.accounts.models import User
from apps.documents.models import Document, DocumentVersion, DriveStatus
from apps.pult.models import PlanRow, PultSettings, TaskWorkflow, WorkflowStatus as WS
from apps.pult.services import ACTIVE, kpi_points, task_metrics

from .models import AgentAction
from .supervision import _notify, report_recipients


@transaction.atomic
def deliver(user, agent, action, day, title, lines, link=None):
    if not lines:
        return 0
    user = User.objects.select_for_update().get(pk=user.pk)
    if AgentAction.objects.filter(user=user, agent=agent, action=action, created_at__date=day).exists():
        return 0
    body = "\n".join(lines)
    AgentAction.objects.create(user=user, agent=agent, action=action, summary=body[:500])
    _notify(user, title, body, link)
    return 1


def broadcast(agent, day, title, lines):
    return sum(deliver(boss, agent, "weekly_review", day, title, lines) for boss in report_recipients())


def plan_review():
    day = timezone.localdate()
    rows = PlanRow.objects.filter(base_finish__isnull=False).exclude(in_plan="Нет").exclude(
        kind__in=["Объект", "Этап"]).select_related("project")
    progress = {w.number: w for w in TaskWorkflow.objects.filter(number__in=rows.values("task")).select_related("task")}
    lines = []
    for row in rows:
        wf = progress.get(row.task)
        if wf and (wf.task.project_id != row.project_id or wf.status == WS.CANCELLED):
            wf = None
        finish = row.actual_finish or row.closed or (wf.finished_at if wf else None)
        pct = row.pct if row.pct is not None else wf.done if wf else 0
        if finish or pct >= 1:
            if not finish or finish < day - timedelta(days=7):
                continue
            state = f"yakun {finish} ({(finish - row.base_finish).days:+d} kun)"
        elif row.base_finish < day:
            state = f"{(day - row.base_finish).days} kun kechikdi, {pct:.0%}"
        elif row.calc_finish and row.calc_finish > row.base_finish:
            state = f"prognoz {row.calc_finish}, {pct:.0%}"
        elif row.base_start and row.base_start < day and not row.actual_start and not pct:
            state = "boshlanish qayd etilmagan"
        else:
            continue
        lines.append(f"{row.project.name} · {row.wbs} {row.name} · {row.owner or '—'} · reja {row.base_finish} · {state}")
    return broadcast("composition", day, "Loyiha tarkibi · reja va amaldagi natija", lines)


def kpi_review():
    day = timezone.localdate()
    start = day - timedelta(days=7)
    settings = PultSettings.load()
    staff = defaultdict(list)
    loads = defaultdict(int)
    revisions = defaultdict(lambda: [0, 0])
    rows = TaskWorkflow.objects.filter(task__assignee__is_active=True).filter(
        Q(status__in=ACTIVE) | Q(status=WS.ACCEPTED, finished_at__gte=start - timedelta(days=7),
                                 finished_at__lt=day)).select_related("task__assignee")
    for wf in rows:
        owner = wf.task.assignee
        if wf.status in ACTIVE:
            loads[owner] += 1
            continue
        revisions[owner][int(wf.finished_at >= start)] += wf.reworks
        if wf.finished_at < start:
            continue
        metrics = task_metrics(wf.task, wf, wf.status, settings)
        delay = metrics["delay"]
        if delay is None:
            staff[owner].append(f"№{wf.number} · reja sanasi yetishmaydi")
            continue
        points = metrics["points"]
        expected = kpi_points(delay, wf.reworks, wf.missed_reports, settings)
        timing = kpi_points(delay, 0, 0, settings) - settings.points_clean
        quality = kpi_points(delay, wf.reworks, 0, settings) - timing
        line = (f"№{wf.number} · {points:g} ball · muddat {delay:+d} kun ({timing:+g}), "
                f"qayta ishlash {wf.reworks} ({quality:+g}), hisobot qoldirilgan {wf.missed_reports} "
                f"({expected - timing - quality:+g})")
        if points != expected:
            line += f" · formula {expected:g}"
        staff[owner].append(line)
    sent = sum(deliver(person, "kpi", "personal_week", day, "KPI · qabul qilingan vazifalar", lines)
               for person, lines in staff.items())
    lines = [f"{p.full_name} · {n} faol vazifa" for p, n in sorted(loads.items(), key=lambda x: -x[1])]
    lines += [f"{p.full_name} · qayta ishlash {old} → {new}" for p, (old, new) in revisions.items() if new > old]
    return sent + broadcast("kpi", day, "KPI · haftalik yuklama va qayta ishlashlar", lines)


def archive_review():
    day = timezone.localdate()
    versions = DocumentVersion.objects.all()
    lines = []
    checks = [
        ("Versiyasiz hujjatlar", Document.objects.filter(versions__isnull=True)),
        ("Faylsiz versiyalar", versions.filter(Q(file="") | Q(file=None), drive_file_id="")),
        ("Drive identifikatori yo‘q", versions.filter(drive_status=DriveStatus.SYNCED, drive_file_id="")),
        ("Drive xatolari", versions.filter(drive_status=DriveStatus.ERROR)),
        ("MDR qaydi kutilmoqda", versions.filter(mdr_state="pending")),
    ]
    for label, qs in checks:
        count = qs.count()
        if count:
            ids = ", ".join(str(pk) for pk in qs.values_list("pk", flat=True)[:5])
            lines.append(f"{label} · {count} · {ids}")
    duplicates = (versions.exclude(drive_file_id="").order_by().values("drive_file_id")
                  .annotate(total=Count("pk")).filter(total__gt=1))
    for item in duplicates[:20]:
        lines.append(f"Drive dublikati · {item['drive_file_id']} × {item['total']}")
    return broadcast("archivist", day, "Arxiv · juma tekshiruvi", lines)


def propose_next_stage(user, task, wf):
    from apps.pult.models import DisciplineConfig
    from apps.pult.services import DESIGN_STAGE, open_section_task

    section = PlanRow.objects.filter(pk=wf.section, project=task.project).first()
    if not section:
        return
    if wf.stage in ("", DESIGN_STAGE):
        estimate = DisciplineConfig.objects.filter(discipline__code=section.code, needs_estimate=True).exists()
        stage = "Смета" if estimate else "Оформление"
    else:
        stage = {"Смета": "Оформление", "Оформление": "Печать"}.get(wf.stage)
    if not stage or open_section_task(task.project, wf.section, stage):
        return
    _notify(user, f"Dispetcher · №{wf.number} · {stage}",
            f"{task.project.name} · {section.name} · keyingi bosqichni tasdiqlang: {stage}.",
            "/tasks/")
