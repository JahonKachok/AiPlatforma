from django import template
from django.urls import reverse

from ..nav import GROUP_EXTRA_TABS, GROUP_HOME, GROUP_TAB_ORDER, HIDDEN_TABS, SECTIONS, allowed_pages, section_url_name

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
        out.append({"key": section, "url": url, "label": label, "active": request.path == url})
    return out


def group_tabs(context, group, active_key=None):
    """Guruh tablari tartib bilan: [{"key", "url", "label", "active"}, ...].
    Ruxsat etilgan Pult bo'limi bo'lmasa — bo'sh ro'yxat. ``active_key`` berilsa,
    faol tab shu kalit bo'yicha belgilanadi (masalan Moliya sahifasining ?tab=...)."""
    if group not in GROUP_HOME:
        return []
    sections = pult_sections(context, group)
    if not sections:
        return []
    request = context["request"]
    url_name, label = GROUP_HOME[group]
    home_url = reverse(url_name)
    home = {"key": "home", "url": home_url, "label": label, "active": request.path == home_url}
    extra = [
        {"key": suffix, "url": f"{home_url}{suffix}", "label": extra_label, "active": False}
        for suffix, extra_label, check in GROUP_EXTRA_TABS.get(group, [])
        if check is None or check(request.user)
    ]
    tabs = [home, *extra, *sections]
    order = GROUP_TAB_ORDER.get(group)
    if order:
        rank = {k: i for i, k in enumerate(order)}
        tabs.sort(key=lambda t: rank.get(t["key"], len(order)))
    if active_key is not None:
        for t in tabs:
            t["active"] = t["key"] == active_key
    return tabs


@register.simple_tag(takes_context=True)
def finance_tabs(context, tab):
    """Moliya sahifasining tablari (Pult sahifalaridagi bilan bir xil tartib)."""
    key = "home" if tab in ("", "dashboard") else f"?tab={tab}"
    return group_tabs(context, "finance", active_key=key)


@register.inclusion_tag("pult/_tabs.html", takes_context=True)
def pult_tabs(context, group):
    """Tablar qatori: guruhning asosiy sahifasi + uning Pult bo'limlari.
    Ruxsat etilgan bo'lim bo'lmasa, qator umuman chizilmaydi."""
    return {"tabs": group_tabs(context, group)}
