"""
Base Django settings for aiplatforma, shared by dev.py and prod.py.
"""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DEBUG=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
# HTTPS domen orqali kirishda POST/CSRF ishlashi uchun, masalan: https://example.uz
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "django_celery_beat",
]

LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.projects",
    "apps.tasks",
    "apps.documents",
    "apps.finance",
    "apps.notifications",
    "apps.requests_app",
    "apps.document_templates",
    "apps.organization",
    "apps.telegram_bot",
    "apps.reports",
    "apps.ai_agents",
    "apps.pult",
    "apps.worker",
    "apps.website",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Right after SecurityMiddleware: a www request is redirected before any
    # session, CSRF or static-file work is done for it.
    "apps.core.middleware.WwwRedirectMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.DarkModeMiddleware",
]

ROOT_URLCONF = "aiplatforma.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
                "apps.core.context_processors.dark_mode",
            ],
        },
    },
]

WSGI_APPLICATION = "aiplatforma.wsgi.application"

DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

# Internationalization
LANGUAGE_CODE = "uz"
LANGUAGES = [
    ("uz", "Özbekça"),
    ("ru", "Русский"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = env("TIME_ZONE", default="Asia/Tashkent")
USE_I18N = True
USE_TZ = True

# Static & media files
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Yuklash limitlari. Fayl hajmining o'zi (50 MB) MaxFileSizeValidator va
# nginx client_max_body_size bilan cheklanadi. Bu yerdagi qiymatlar faqat
# xotirada nima saqlanishini belgilaydi: 5 MB dan katta fayl diskka
# (vaqtinchalik faylga) yoziladi — aks holda bir nechta parallel 50 MB'lik
# yuklash kichik serverning RAM'ini to'ldirib qo'yardi. DATA_... fayllardan
# tashqari so'rov tanasi uchun; oddiy formalar uchun 5 MB yetarlidan ko'p.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# Celery
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://localhost:6379/0")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://localhost:6379/0")
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Telegram bot
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN", default="")
WORKER_TOKEN = env("WORKER_TOKEN", default="")
GASTEC_DIRECTOR_EMAIL = env("GASTEC_DIRECTOR_EMAIL", default="")
GASTEC_ACCOUNTANT_EMAIL = env("GASTEC_ACCOUNTANT_EMAIL", default="")
GASTEC_MDR_SPREADSHEET_ID = env("GASTEC_MDR_SPREADSHEET_ID", default="")
GASTEC_MDR_TAB = env("GASTEC_MDR_TAB", default="MDR")
GASTEC_MDR_COLUMNS = env.json("GASTEC_MDR_COLUMNS", default={})
GASTEC_MDR_HEADER_ROW = env.int("GASTEC_MDR_HEADER_ROW", default=1)
TELEGRAM_BOT_USERNAME = env("TELEGRAM_BOT_USERNAME", default="")

# Email
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@gastec.local")

FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:8000")

# AI agents. Kalitlar bo'sh bo'lsa agentlar jimgina o'tkazib yuboriladi.
# AI_PROVIDER bo'sh bo'lsa avtomatik tanlanadi: GEMINI_API_KEY bo'lsa gemini,
# aks holda ANTHROPIC_API_KEY bo'lsa anthropic.
AI_PROVIDER = env("AI_PROVIDER", default="")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
AI_MODEL = env("AI_MODEL", default="claude-opus-5-5")
GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
# Ovozli xabarlar transkripsiyasi (apps/ai_agents/services.transcribe).
STT_PROVIDER = env("STT_PROVIDER", default="")
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
STT_MODEL = env("STT_MODEL", default="")
STT_LOCAL_MODEL = env("STT_LOCAL_MODEL", default="")
AI_OFFICE_API_KEY = env("AI_OFFICE_API_KEY", default="")
AI_OFFICE_MODEL = env("AI_OFFICE_MODEL", default="gemini-2.5-flash")
GEMINI_MODEL = env("GEMINI_MODEL", default="gemini-3.5-flash")
# Asosiy model band (503) bo'lganda ishlatiladigan zaxira model.
GEMINI_FALLBACK_MODEL = env("GEMINI_FALLBACK_MODEL", default="gemini-3.1-flash-lite")
