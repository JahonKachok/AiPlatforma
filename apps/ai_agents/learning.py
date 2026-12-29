"""Agentlarning o'z-o'zini o'rgatishi va Telegram'dagi «agentlar qo'llanmasi».

O'rganish sikli:
1. Agent javob beradi; bot ostiga «✏️ O'rgatish» tugmasini qo'yadi
   (moliya amali bekor qilinganda ham shu tugma chiqadi).
2. Foydalanuvchi nima noto'g'ri bo'lganini erkin yozadi.
3. `learn()` — LLM tuzatishdan bitta qisqa, umumiy qoida chiqaradi
   (AI ishlamasa — tuzatish matnining o'zi saqlanadi) va AgentMemory'ga yozadi.
4. Agentda qoidalar MEMORY_LIMIT dan oshsa — `consolidate()` ularni LLM bilan
   takrorlarsiz qisqa ro'yxatga jamlaydi (xotira o'smaydi, prompt token tejaydi).
5. Keyingi so'rovlarda qoidalar agent promptiga qo'shiladi (`memory_rules`).

Qo'llanma: /agents — umumiy sxema + har bir agent kartasi (nima qiladi,
qanday ishlaydi, misollar, nimalarni o'rgangan, 30 kunlik statistika).
"""
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from apps.telegram_bot.texts import t

from . import prompts
from .models import AgentMemory, AILog
from .services import ask_json

MEMORY_LIMIT = 8
STATS_DAYS = 30

# Qo'llanmadagi tartib: kalit -> emoji. Matnlar texts.py'da: agent.<kalit>, agent.<kalit>.how
CATALOG = {
    "chat": "🤖",
    "dispatcher": "📋",
    "kpi": "📈",
    "treasurer": "💰",
    "quartermaster": "🏢",
    "archivist": "🗄",
    "translator": "🌐",
    "printer": "🖨",
    "revisor": "🔢",
    "gost": "📐",
    "norm_control": "✅",
    "drawing_pipeline": "🏭",
    "secretary": "✉️",
    "tkp": "🧾",
    "composition": "📑",
}
# AILog.agent nomlari (chat AI'si "telegram" deb yoziladi)
_LOG_NAMES = {"chat": ["telegram"]}
# O'rgatib bo'lmaydigan agentlar: qat'iy kod qoidalari bilan ishlaydi
NOT_TRAINABLE = {"kpi", "dispatcher", "revisor", "composition", "tkp"}


def label(key, lang):
    return f"{CATALOG.get(key, '🤖')} {t(f'agent.{key}', lang)}" if key in CATALOG else t("agent.all", lang)


# ---------------------------------------------------------------- xotira

def _rules_qs(user, agent):
    return AgentMemory.objects.filter(Q(user=user) | Q(user__isnull=True), agent__in=[agent, "*"])


def memory_rules(user, agent):
    """Agent promptining oxiriga qo'shiladigan foydalanuvchi qoidalari."""
    rows = list(_rules_qs(user, agent).values_list("text", flat=True)[:MEMORY_LIMIT])
    return ("\nUser rules (always apply):\n- " + "\n- ".join(rows)) if rows else ""


def learn(user, agent, correction, request="", result=""):
    """Tuzatishdan saboq chiqaradi va saqlaydi. Saqlangan qoida matnini qaytaradi."""
    correction = (correction or "").strip()
    if not correction:
        return ""
    agent = agent if agent in CATALOG else "*"
    data = ask_json(
        prompts.LESSON,
        f"agent={agent}\nuser_request={request[:600]}\nagent_result={result[:600]}\ncorrection={correction[:800]}",
        prompts.LESSON_SCHEMA, agent="learning", max_tokens=300,
    )
    rule = ((data or {}).get("rule") or correction).strip()[:500]
    if data and data.get("scope") == "all":
        agent = "*"
    if not AgentMemory.objects.filter(user=user, agent=agent, text__iexact=rule).exists():
        AgentMemory.objects.create(user=user, agent=agent, text=rule, source=AgentMemory.Source.LEARNED)
        if AgentMemory.objects.filter(user=user, agent=agent).count() > MEMORY_LIMIT:
            consolidate(user, agent)
    return rule


def consolidate(user, agent):
    """Qoidalarni takrorlarsiz, ziddiyatsiz qisqa ro'yxatga jamlaydi.
    Yangisi eskisiga zid bo'lsa — yangisi ustun (ro'yxat yangidan eskiga)."""
    rows = list(AgentMemory.objects.filter(user=user, agent=agent))
    data = ask_json(prompts.CONSOLIDATE, "\n".join(f"- {r.text}" for r in rows),
                    prompts.CONSOLIDATE_SCHEMA, agent="learning", max_tokens=800)
    rules = [r.strip()[:500] for r in (data or {}).get("rules", []) if r and r.strip()]
    if not rules or len(rules) > MEMORY_LIMIT:
        # AI yo'q yoki natija yaroqsiz — eng eskilarini tashlaymiz.
        AgentMemory.objects.filter(pk__in=[r.pk for r in rows[MEMORY_LIMIT:]]).delete()
        return False
    AgentMemory.objects.filter(pk__in=[r.pk for r in rows]).delete()
    # created_at bo'yicha tartib saqlansin: birinchi qoida — eng yangisi.
    for text in reversed(rules):
        AgentMemory.objects.create(user=user, agent=agent, text=text, source=AgentMemory.Source.LEARNED)
    return True


def forget(user, agent=None, pk=None):
    """Foydalanuvchining o'z qoidalarini o'chiradi (umumiy qoidalar — faqat admin paneldan)."""
    qs = AgentMemory.objects.filter(user=user)
    if pk is not None:
        qs = qs.filter(pk=pk)
    elif agent is not None:
        qs = qs.filter(agent=agent)
    return qs.delete()[0]


# ---------------------------------------------------------------- qo'llanma

def _stats(key):
    names = _LOG_NAMES.get(key, [key])
    since = timezone.now() - timedelta(days=STATS_DAYS)
    row = AILog.objects.filter(agent__in=names, created_at__gte=since).aggregate(
        total=Count("id"), ok=Count("id", filter=Q(status=AILog.Status.SUCCESS)))
    return row["total"], row["ok"]


def overview(user, lang):
    """/agents: umumiy ishlash sxemasi va agentlar tugmalari -> (matn, tugmalar)."""
    learned = AgentMemory.objects.filter(user=user).count() if user else 0
    text = t("agent.overview", lang, learned=learned)
    keys = list(CATALOG)
    buttons = [[(label(k, lang), f"ai:i:{k}") for k in keys[i:i + 2]] for i in range(0, len(keys), 2)]
    if learned:
        buttons.append([(t("agent.btn_learned", lang), "ai:l")])
    return text, buttons


def card(user, key, lang):
    """Bitta agent kartasi -> (matn, tugmalar)."""
    from html import escape

    total, ok = _stats(key)
    parts = [f"<b>{label(key, lang)}</b>", "", t(f"agent.{key}.how", lang), ""]
    if total:
        parts.append(t("agent.stats", lang, days=STATS_DAYS, total=total, pct=round(ok * 100 / total)))
    if key in NOT_TRAINABLE:
        parts.append(t("agent.fixed_rules", lang))
    else:
        rules = list(_rules_qs(user, key)[:MEMORY_LIMIT]) if user else []
        if rules:
            parts.append(t("agent.rules_title", lang))
            parts += [f"• {escape(r.text)}" + ("" if r.user_id else " 🌐") for r in rules]
        else:
            parts.append(t("agent.no_rules", lang))
        parts.append(t("agent.teach_hint", lang))
    buttons = []
    if key not in NOT_TRAINABLE:
        row = [(t("agent.btn_teach", lang), f"ai:t:{key}")]
        if user and AgentMemory.objects.filter(user=user, agent=key).exists():
            row.append((t("agent.btn_forget", lang), f"ai:f:{key}"))
        buttons.append(row)
    buttons.append([(t("agent.btn_back", lang), "ai:o")])
    return "\n".join(parts), buttons


def learned_list(user, lang):
    """Foydalanuvchining barcha o'rgatilgan qoidalari, har biri o'chirish tugmasi bilan."""
    from html import escape

    rows = list(AgentMemory.objects.filter(user=user)[:30])
    if not rows:
        return t("agent.no_rules", lang), [[(t("agent.btn_back", lang), "ai:o")]]
    lines = [t("agent.learned_title", lang)]
    buttons = []
    for n, r in enumerate(rows, 1):
        mark = "🧠" if r.source == AgentMemory.Source.LEARNED else "📝"
        lines.append(f"{n}. {mark} <i>{escape(label(r.agent, lang))}</i>: {escape(r.text)}")
        buttons.append((f"🗑 {n}", f"ai:d:{r.pk}"))
    rows_btn = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    rows_btn.append([(t("agent.btn_back", lang), "ai:o")])
    return "\n".join(lines), rows_btn
