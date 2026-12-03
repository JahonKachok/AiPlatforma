from django.contrib import admin

from .models import AgentAction, AgentMemory, AILog, InventoryItem, KpiPublication, SupplyRequest


@admin.register(AILog)
class AILogAdmin(admin.ModelAdmin):
    list_display = ["agent", "provider", "model", "status", "duration_ms", "created_at"]
    list_filter = ["status", "provider", "agent"]
    search_fields = ["prompt", "response", "error"]
    readonly_fields = [f.name for f in AILog._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(AgentMemory)
class AgentMemoryAdmin(admin.ModelAdmin):
    list_display = ["agent", "text", "source", "user", "created_at"]
    list_filter = ["agent", "source"]
    search_fields = ["text"]


@admin.register(AgentAction)
class AgentActionAdmin(admin.ModelAdmin):
    """Agent jurnali: kim, nima, qachon; «Orqaga qaytarish» amali."""

    list_display = ["created_at", "user", "agent", "summary", "undone_at"]
    list_filter = ["agent", "action"]
    search_fields = ["summary"]
    readonly_fields = [f.name for f in AgentAction._meta.fields]
    actions = ["undo_selected"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="Orqaga qaytarish (откат)")
    def undo_selected(self, request, queryset):
        from . import journal

        done = sum(journal.undo(request.user, entry.pk) == "jr.undone" for entry in queryset)
        self.message_user(request, f"Qaytarildi: {done} / {queryset.count()}")


@admin.register(KpiPublication)
class KpiPublicationAdmin(admin.ModelAdmin):
    list_display = ["month", "approved_by", "approved_at", "sent"]


@admin.register(SupplyRequest)
class SupplyRequestAdmin(admin.ModelAdmin):
    list_display = ["number", "requested_by", "text", "amount", "currency", "status", "decided_by"]
    list_filter = ["status", "category"]
    search_fields = ["text"]


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = ["name", "quantity", "category", "location", "responsible", "written_off"]
    list_filter = ["category", "written_off"]
    search_fields = ["name", "location"]
