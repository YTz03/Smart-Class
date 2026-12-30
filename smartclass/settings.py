import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DEBUG", "False").strip().lower() in ("1", "true", "yes")

_DEV_SECRET_KEY = "smartclass-dev-only-secret-key-change-me-2026"
SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = _DEV_SECRET_KEY
    else:
        raise ImproperlyConfigured(
            "SECRET_KEY must be set when DEBUG is off. "
            "Set the SECRET_KEY environment variable, or set DEBUG=True for local development."
        )

SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get(
        "ALLOWED_HOSTS", ".run.app,.a.run.app,.cloud.run,localhost,127.0.0.1,web,testserver"
    ).split(",")
    if h.strip()
]
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CSRF_TRUSTED_ORIGINS", "https://*.run.app,https://*.a.run.app,https://*.cloud.run"
    ).split(",")
    if o.strip()
]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "classroom",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "smartclass.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "smartclass.wsgi.application"


def _parse_postgres_url(url: str) -> dict:
    parsed = urlparse(url)
    if parsed.scheme not in ("postgres", "postgresql"):
        raise RuntimeError(
            f"Unsupported DATABASE_URL scheme '{parsed.scheme}'. PostgreSQL 16 is required (no SQLite)."
        )
    query_host = parse_qs(parsed.query).get("host", [""])[0]
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or query_host or "db",
        "PORT": str(parsed.port or 5432),
        "CONN_MAX_AGE": 60,
    }


if os.environ.get("DB_HOST", "").strip():
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "").strip(),
            "USER": os.environ.get("DB_USER", "").strip(),
            "PASSWORD": os.environ.get("DB_PASSWORD", "").strip(),
            "HOST": os.environ.get("DB_HOST", "").strip(),
            "PORT": os.environ.get("DB_PORT", "").strip(),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASE_URL = os.environ.get(
        "DATABASE_URL", "postgres://smartclass:smartclass@db:5432/smartclass"
    ).strip()
    DATABASES = {"default": _parse_postgres_url(DATABASE_URL)}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Jerusalem"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/lecturer/"
LOGOUT_REDIRECT_URL = "/"

DATA_UPLOAD_MAX_MEMORY_SIZE = 52_428_800
FILE_UPLOAD_MAX_MEMORY_SIZE = 52_428_800

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
YOLO_MODEL_PATH = os.environ.get("YOLO_MODEL_PATH", "/opt/models/yolov8n.onnx")


# AI tutor and AI time limits (see specs/001-ai-tutor/data-model.md).
def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


TUTOR_DAILY_LIMIT = _env_int("TUTOR_DAILY_LIMIT", 30)
TUTOR_MAX_MESSAGE_CHARS = _env_int("TUTOR_MAX_MESSAGE_CHARS", 2000)
TUTOR_HISTORY_MESSAGES = _env_int("TUTOR_HISTORY_MESSAGES", 10)
TUTOR_ANSWER_DEADLINE_SECONDS = _env_int("TUTOR_ANSWER_DEADLINE_SECONDS", 25)
TUTOR_ATTEMPT_TIMEOUT_SECONDS = _env_int("TUTOR_ATTEMPT_TIMEOUT_SECONDS", 12)
TUTOR_MAX_PARALLEL_ANSWERS = _env_int("TUTOR_MAX_PARALLEL_ANSWERS", 32)
CONFUSION_SUMMARY_DEADLINE_SECONDS = _env_int("CONFUSION_SUMMARY_DEADLINE_SECONDS", 60)
CONFUSION_MIN_STUDENTS = _env_int("CONFUSION_MIN_STUDENTS", 3)
GEMINI_LONG_DEADLINE_SECONDS = _env_int("GEMINI_LONG_DEADLINE_SECONDS", 240)
GEMINI_LONG_ATTEMPT_TIMEOUT_SECONDS = _env_int("GEMINI_LONG_ATTEMPT_TIMEOUT_SECONDS", 120)
LESSON_MAX_FILES = _env_int("LESSON_MAX_FILES", 5)
LESSON_MAX_TEXT_CHARS = _env_int("LESSON_MAX_TEXT_CHARS", 120000)
