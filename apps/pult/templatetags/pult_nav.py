from django import template
from django.urls import reverse

from ..nav import GROUP_EXTRA_TABS, GROUP_HOME, HIDDEN_TABS, SECTIONS, allowed_pages, section_url_name

register = template.Library()


@register.simple_tag(takes_context=True)
def pult_sections(context, group):
    """Menyu guruhidagi, foydalanuvchiga ruxsat etilgan Pult bo'limlari:
    [{"url", "label", "active"}, ...] — tablar qatorini chizish uchun."""
    request = context["request"]
    allowed = set(allowed_pages(request.user))
    out = []
    for section, (sec_group, _route, label) in SECTIONS.items():
        if sec_group != group or section not in allowed or section in HIDDEN_TABS:
            continue
        url = reverse(f"pult:{section_url_name(section)}")
        out.append({"url": url, "label": label, "active": request.path == url})
    return out


@register.inclusion_tag("pult/_tabs.html", takes_context=True)
def pult_tabs(context, group):
    """Tablar qatori: guruhning asosiy sahifasi + uning Pult bo'limlari.
    Ruxsat etilgan bo'lim bo'lmasa, qator umuman chizilmaydi."""
    if group not in GROUP_HOME:
        return {"tabs": []}
    sections = pult_sections(context, group)
    url_name, label = GROUP_HOME[group]
    home_url = reverse(url_name)
    home = {"url": home_url, "label": label, "active": context["request"].path == home_url}
    user = context["request"].user
    extra = [
        {"url": f"{home_url}{suffix}", "label": extra_label, "active": False}
        for suffix, extra_label, check in GROUP_EXTRA_TABS.get(group, [])
        if check is None or check(user)
    ]
    return {"tabs": [home, *extra, *sections] if sections else []}
