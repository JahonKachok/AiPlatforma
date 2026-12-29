import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.validators import IMAGE_EXTENSIONS, AllowedExtensionsValidator, MaxFileSizeValidator


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.ADMIN)
        extra_fields.setdefault("full_name", email)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True")
        return self._create_user(email, password, **extra_fields)


class Discipline(models.Model):
    """A specialization/work area an employee can be assigned to (e.g. Architecture,
    Structural). Managed as data (via the admin) so new ones can be added without a
    code change."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class User(AbstractBaseUser, PermissionsMixin):
    class Role(models.TextChoices):
        ADMIN = "admin", _("Admin")
        MANAGER = "manager", _("Manager")
        FINANCE = "finance", _("Finance")
        GIP = "gip", _("GIP")
        GIP_ASSISTANT = "gip_assistant", _("GIP assistant")
        DESIGNER = "designer", _("Designer")
        REVIEWER = "reviewer", _("Reviewer")
        CLIENT = "client", _("Client")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=255)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.DESIGNER)
    department = models.CharField(max_length=255, blank=True, null=True)
    disciplines = models.ManyToManyField(Discipline, blank=True, related_name="users", verbose_name=_("Disciplines"))
    discipline_other = models.CharField(max_length=255, blank=True, null=True, verbose_name=_("Other discipline"))
    phone = models.CharField(max_length=50, blank=True, null=True)
    avatar = models.ImageField(
        upload_to="avatars/", blank=True, null=True,
        validators=[MaxFileSizeValidator(2), AllowedExtensionsValidator(IMAGE_EXTENSIONS)],
    )
    telegram_chat_id = models.CharField(max_length=64, blank=True, null=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)

    totp_secret = models.CharField(max_length=64, blank=True, null=True)
    two_factor_enabled = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name or self.email

    def get_short_name(self):
        return self.full_name.split()[0] if self.full_name else self.email


def approval_admins():
    return User.objects.filter(models.Q(role=User.Role.ADMIN) | models.Q(is_superuser=True), is_active=True)


def can_confirm(user):
    return bool(user and user.is_active and (user.is_superuser or user.role == User.Role.ADMIN))


class LoginJournal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="login_journal")
    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.CharField(max_length=512, blank=True, null=True)
    status = models.CharField(max_length=20, default="success")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.email} @ {self.created_at:%Y-%m-%d %H:%M} ({self.status})"


NOTIFICATION_TYPES = ["task", "deadline", "approval", "comment", "finance", "document", "system"]
NOTIFICATION_CHANNELS = ["site", "email", "telegram"]


class NotificationPreference(models.Model):
    """Har bir hodisa turi uchun 3 kanal (sayt/email/telegram) matritsasi.

    `channels` JSON ko'rinishi: {"task": {"site": true, "email": false, ...}, ...}
    Kalit yo'q bo'lsa — yoqilgan hisoblanadi (default True)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="notification_preference")
    channels = models.JSONField(default=dict, blank=True)

    def allows_channel(self, notification_type: str, channel: str) -> bool:
        return bool(self.channels.get(notification_type, {}).get(channel, True))

    def allows(self, notification_type: str) -> bool:
        """Sayt (qo'ng'iroqcha) kanali — bazaga yozuv yaratish sharti."""
        return self.allows_channel(notification_type, "site")

    def __str__(self):
        return f"Preferences for {self.user.email}"
