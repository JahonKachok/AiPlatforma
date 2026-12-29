from apps.accounts.models import User

_PRIVILEGED_ROLES = {User.Role.ADMIN, User.Role.MANAGER}

# Who may be picked in the "send for review" dialog.
REVIEWER_ROLES = (
    User.Role.GIP, User.Role.GIP_ASSISTANT, User.Role.REVIEWER,
    User.Role.MANAGER, User.Role.ADMIN,
)

_EXECUTOR_TRANSITIONS = {
    "new": {"in_progress"},
    "in_progress": {"review"},
    "revision": {"review"},
}


def is_privileged(user):
    return user.is_superuser or user.role in _PRIVILEGED_ROLES


def resolve_reviewer(task):
    """Whoever checks this task once it reaches 'review': the person picked
    when it was sent, otherwise the GIP responsible for the task's section
    (falling back to that section's sub-object)."""
    if task.reviewer_id:
        return task.reviewer
    if task.section_id:
        if task.section.gip_id:
            return task.section.gip
        sub_object = task.section.sub_object
        if sub_object and sub_object.gip_id:
            return sub_object.gip
    return None


def reviewer_candidates():
    """Active employees who can be sent a task to check."""
    return User.objects.filter(is_active=True, role__in=REVIEWER_ROLES).order_by("full_name")


def can_change_task_status(user, task, new_status):
    if new_status == task.status:
        return True
    from apps.pult.models import WorkflowStatus
    workflow = getattr(task, "workflow", None)
    if (new_status in ("approved", "completed", "revision") or task.status in ("review", "approved", "completed")
            or workflow and workflow.status in (WorkflowStatus.APPROVAL, WorkflowStatus.DAYS_PROPOSED)):
        from apps.accounts.models import can_confirm
        return can_confirm(user) and user.pk != task.assignee_id
    if is_privileged(user):
        return True
    reviewer = resolve_reviewer(task)
    if reviewer is not None and reviewer.id == user.id:
        return True
    if task.assignee_id == user.id:
        return new_status in _EXECUTOR_TRANSITIONS.get(task.status, set())
    return False


def can_manage_task(user, task):
    """To'liq tahrirlash va o'chirish: imtiyozli rollar, loyihada tahrir
    huquqi borlar yoki vazifa muallifi. Ilgari loyihani faqat ko'ra oladigan
    har kim istalgan vazifani o'chirib yoki ijrochisini almashtirib qo'ya
    olardi; ijrochi holatni alohida (tekshiriladigan) tugmalar orqali
    o'zgartiradi."""
    from apps.projects.permissions import can_edit_project

    return is_privileged(user) or task.creator_id == user.id or can_edit_project(user, task.project)


def allowed_status_targets(user, task):
    from .models import Task

    return {v for v, _l in Task.Status.choices if v != task.status and can_change_task_status(user, task, v)}
