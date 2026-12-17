from django import template

register = template.Library()

_STATUS_VARIANT = {
    "draft": "default",
    "review": "warning",
    "approved": "success",
    "rejected": "danger",
    "archived": "purple",
}

_APPROVAL_VARIANT = {
    "pending": "warning",
    "approved": "success",
    "rejected": "danger",
    "revision": "info",
}

_BADGE_CLASSES = {
    "default": "badge badge-default",
    "success": "badge badge-success",
    "warning": "badge badge-warning",
    "danger": "badge badge-danger",
    "info": "badge badge-info",
    "purple": "badge badge-purple",
}


@register.filter
def document_status_badge(status):
    return _BADGE_CLASSES[_STATUS_VARIANT.get(status, "default")]


@register.filter
def approval_status_badge(status):
    return _BADGE_CLASSES[_APPROVAL_VARIANT.get(status, "default")]


@register.filter
def filesizeformat_short(num_bytes):
    try:
        num = float(num_bytes)
    except (TypeError, ValueError):
        return "—"
    for unit in ["B", "KB", "MB", "GB"]:
        if num < 1024:
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


@register.filter
def folder_path(document):
    """«Loyiha / Obyekt / Pod-obyekt / Intizom» — hujjat qaysi papkada turgani."""
    from apps.documents.services import folder_parts

    return " / ".join(folder_parts(document))


@register.filter
def drive_folder_url(folder_id):
    from apps.documents.drive import folder_url

    return folder_url(folder_id) if folder_id else ""


@register.filter
def drive_file_url(file_id):
    from apps.documents.drive import file_url

    return file_url(file_id) if file_id else ""


@register.filter
def source_type_label(doc_type):
    """Dastlabki ma'lumot turi nomi (Геология, АПЗ, ...) yoki bo'sh satr."""
    from apps.documents.services import SOURCE_DOC_TYPES

    return dict(SOURCE_DOC_TYPES).get(doc_type or "", "")


@register.filter
def server_folder_query(document):
    """Hujjat turgan papka platformaning o'zida: «Документы» ro'yxati shu loyiha /
    obyekt / fan filtri bilan (Drive ulanmagan yoki hali sinxronlanmagan bo'lsa)."""
    from urllib.parse import urlencode

    from apps.documents.services import SOURCE_DOC_TYPES

    params = {"project": document.project_id}
    section = document.section
    if section is not None:
        if section.sub_object_id:
            params["sub_object"] = section.sub_object_id
        params["discipline"] = section.discipline_id
    elif document.doc_type in dict(SOURCE_DOC_TYPES):
        params["sub_object"] = "source"
        params["discipline"] = f"src:{document.doc_type}"
    return urlencode(params)
