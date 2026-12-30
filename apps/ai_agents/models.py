"""AI-agent chaqiruvlari jurnali (AI Audit Logs).

Har bir AI so'rovi — provayderi, modeli, prompti, javobi va davomiyligi bilan —
shu yerga yoziladi. Log yozishdagi xato agent ishini to'xtatmasligi kerak
(services.ask_ai dagi try/except ga qarang).
"""
import uuid

from django.db import models
from django.utils import timezone


class AgentAssignment(models.Model):
    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE)
    batch = models.UUIDField(default=uuid.uuid4)
    position = models.PositiveSmallIntegerField(default=0)
    brief = models.TextField(max_length=2000)
    agent = models.CharField(max_length=32, blank=True)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.SET_NULL)
    due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    result = models.TextField(blank=True)
    job = models.OneToOneField("worker.WorkerJob", null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    assigned_at = models.DateTimeField(default=timezone.now, db_index=True)
    reminded_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "batch", "position"], name="unique_agent_batch_item"),
        ]


class CoordinatorRun(models.Model):
    """Har bir davriy tekshiruvning oxirgi muvaffaqiyatli natijasi."""

    name = models.CharField(max_length=40, primary_key=True)
    finished_at = models.DateTimeField(auto_now=True)
    result = models.CharField(max_length=64)


class AILog(models.Model):
    class Status(models.TextChoices):
        SUCCESS = "success", "Muvaffaqiyatli"
        EMPTY = "empty", "Bo'sh javob"
        ERROR = "error", "Xato"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    agent = models.CharField(max_length=64, blank=True, db_index=True)
    provider = models.CharField(max_length=32, blank=True)
    model = models.CharField(max_length=64, blank=True)
    system = models.TextField(blank=True)
    prompt = models.TextField(blank=True)
    response = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices)
    error = models.TextField(blank=True)
    duration_ms = models.PositiveIntegerField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI log"
        verbose_name_plural = "AI loglar"

    def __str__(self):
        return f"{self.agent or 'ai'} · {self.provider} · {self.created_at:%Y-%m-%d %H:%M}"


class AgentMemory(models.Model):
    """Foydalanuvchi tuzatishlari («eslab qol: matn ustma-ust tushmasin») —
    keyingi so'rovlarda shu agentning promptiga qisqa qoida bo'lib qo'shiladi.
    agent="*" — barcha agentlar uchun. source=learned — agent tuzatishdan o'zi
    chiqargan saboq (learning.py)."""

    class Source(models.TextChoices):
        USER = "user", "Foydalanuvchi aytgan"
        LEARNED = "learned", "Agent o'rgangan"

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, null=True, blank=True,
                             related_name="agent_memories")
    agent = models.CharField(max_length=32, default="*", db_index=True)
    text = models.CharField(max_length=500)
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.USER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI xotira (tuzatish)"
        verbose_name_plural = "AI xotira (tuzatishlar)"

    def __str__(self):
        return f"{self.agent}: {self.text[:60]}"


class PendingAction(models.Model):
    """AI tushungan, lekin foydalanuvchi hali tasdiqlamagan amal (masalan, moliya
    yozuvi). Telegram tugmasi «ag:ok:<id>» bilan bajariladi."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="ai_pending_actions")
    kind = models.CharField(max_length=32)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.kind} · {self.user_id}"


class OfficeEmployee(models.Model):
    key = models.SlugField(primary_key=True)
    name = models.CharField(max_length=60)
    role = models.CharField(max_length=80)
    description = models.CharField(max_length=240)


class OfficeLead(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Yangi"
        CONTACTED = "contacted", "Bog‘lanildi"

    employee = models.ForeignKey(OfficeEmployee, on_delete=models.PROTECT)
    brief = models.TextField()
    price = models.PositiveBigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status, default=Status.NEW)
    created_at = models.DateTimeField(auto_now_add=True)


class OfficeTask(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Yangi"
        WORKING = "working", "Ishlayapti"
        READY = "ready", "Tayyor"
        ERROR = "error", "Xatolik"

    employee = models.ForeignKey(OfficeEmployee, on_delete=models.PROTECT)
    lead = models.ForeignKey(OfficeLead, on_delete=models.PROTECT, null=True, blank=True)
    brief = models.TextField()
    status = models.CharField(max_length=12, choices=Status, default=Status.NEW)
    run_token = models.UUIDField(null=True, editable=False)
    started_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class OfficeResult(models.Model):
    task = models.OneToOneField(OfficeTask, on_delete=models.CASCADE, related_name="result")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class AgentAction(models.Model):
    """Agent jurnali (ТЗ: «кто, что, когда»; любую запись можно откатить).

    Agent bajargan har bir yozuv shu yerga tushadi. ``undo`` — orqaga qaytarish
    uchun kerakli ma'lumot (journal.py dagi ishlovchilar uni o'qiydi);
    bo'sh bo'lsa amal faqat qayd etiladi (masalan, yuborilgan xabar)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="agent_actions")
    agent = models.CharField(max_length=32, db_index=True)
    action = models.CharField(max_length=48)
    summary = models.CharField(max_length=500)
    undo = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="+")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Agent jurnali"
        verbose_name_plural = "Agent jurnali"

    @property
    def can_undo(self):
        return bool(self.undo) and self.undone_at is None

    def __str__(self):
        return f"{self.created_at:%d.%m %H:%M} · {self.agent} · {self.summary[:60]}"


class KpiPublication(models.Model):
    """Oy reytingi: rahbar tasdiqlagach hammaga e'lon qilinadi (KPI-analitik)."""

    month = models.DateField(unique=True)  # oyning 1-kuni
    table = models.JSONField(default=list)
    approved_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, related_name="+")
    approved_at = models.DateTimeField(auto_now_add=True)
    sent = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-month"]
        verbose_name = "KPI e'loni"
        verbose_name_plural = "KPI e'lonlari"

    def __str__(self):
        return f"KPI {self.month:%m.%Y}"


class SupplyRequest(models.Model):
    """Zavxoz zayavkasi: xodim so'raydi -> rahbar tasdiqlaydi -> moliyada qator."""

    class Status(models.TextChoices):
        NEW = "new", "Yangi"
        APPROVED = "approved", "Tasdiqlangan"
        REJECTED = "rejected", "Rad etilgan"

    number = models.PositiveIntegerField(unique=True)
    requested_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="supply_requests")
    text = models.CharField(max_length=500)
    category = models.CharField(max_length=32, default="other")
    amount = models.FloatField(default=0)
    currency = models.CharField(max_length=3, default="UZS")
    period = models.CharField(max_length=10, default="once")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW, db_index=True)
    decided_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    expense = models.ForeignKey("finance.AdministrativeExpense", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Zavxoz zayavkasi"
        verbose_name_plural = "Zavxoz zayavkalari"

    def __str__(self):
        return f"№{self.number} {self.text[:50]}"


class InventoryItem(models.Model):
    """Zavxoz: ofis inventari (mebel, texnika). Tasdiqlangan zayavkadan avtomatik
    yoki Telegram/admin orqali qo'shiladi; hisobdan chiqarish — «written_off»."""

    name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1)
    category = models.CharField(max_length=32, default="inventory")
    location = models.CharField(max_length=120, blank=True, default="")
    responsible = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    request = models.ForeignKey(SupplyRequest, on_delete=models.SET_NULL, null=True, blank=True, related_name="items")
    written_off = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Inventar"
        verbose_name_plural = "Inventar"

    def __str__(self):
        return f"{self.name} × {self.quantity}"
