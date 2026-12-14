"""gastec.uz ochiq sayti matnlari. Bitta yozuv (singleton) — admin panelda
tahrirlanadi, shuning uchun kompaniya ma'lumotlari kodga yozilmaydi."""
from django.db import models
from django.utils.translation import gettext_lazy as _


class SiteContent(models.Model):
    headline = models.CharField(_("Headline"), max_length=200, default="GASTEC")
    tagline = models.CharField(
        _("Tagline"), max_length=300, blank=True,
        default="Проектирование и инжиниринг: от исходных данных до рабочей документации",
    )
    about = models.TextField(_("About the company"), blank=True, default="")
    services = models.TextField(
        _("Services"), blank=True, default="",
        help_text=_("One service per line. Empty — the platform's disciplines are listed."),
    )
    phone = models.CharField(_("Phone"), max_length=100, blank=True, default="")
    email = models.EmailField(_("Email"), blank=True, default="")
    address = models.CharField(_("Address"), max_length=300, blank=True, default="")
    telegram = models.CharField(_("Telegram"), max_length=100, blank=True, default="", help_text=_("For example: @gastec_uz"))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Website content")
        verbose_name_plural = _("Website content")

    def __str__(self):
        return str(_("Website content"))

    @classmethod
    def load(cls):
        obj = cls.objects.first()
        return obj if obj is not None else cls.objects.create()

    def service_list(self):
        return [line.strip(" -•\t") for line in self.services.splitlines() if line.strip(" -•\t")]
