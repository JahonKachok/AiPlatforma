from django.contrib import admin

from .models import SiteContent


@admin.register(SiteContent)
class SiteContentAdmin(admin.ModelAdmin):
    list_display = ("headline", "phone", "email", "updated_at")

    def has_add_permission(self, request):
        # Bitta yozuv: «Добавить» faqat hali hech narsa bo'lmaganda.
        return not SiteContent.objects.exists()
