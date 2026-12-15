# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
import secrets
import tempfile
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from . import local_glm
from .sandbox import directory as sandbox_directory


def secret(name, env=os.environ):
    file = env.get(f"{name}_FILE")
    plain = env.get(name, "")
    if not file:
        return plain
    if plain:
        raise ImproperlyConfigured(f"Choose a single source for {name}")
    try:
        return Path(file).read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, ValueError) as err:
        raise ImproperlyConfigured(f"Cannot read {name} file") from err


BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_DIR = BASE_DIR / ".local"
SANDBOX = os.environ.get("PORTFOLD_SANDBOX", "")
if SANDBOX:
    if os.environ.get("PORTFOLD_ENV") != "local":
        raise ImproperlyConfigured("Only the loopback launcher can run a sandbox.")
    try:
        LOCAL_DIR = sandbox_directory(LOCAL_DIR, SANDBOX)
    except (OSError, ValueError) as err:
        raise ImproperlyConfigured("Invalid sandbox storage or name.") from err
    FILE_UPLOAD_TEMP_DIR = str(LOCAL_DIR / "uploads")
LOCAL_DIR.mkdir(mode=0o700, exist_ok=True)
PRODUCTION = os.environ.get("PORTFOLD_ENV") == "production"
DEBUG = os.environ.get("PORTFOLD_DEBUG") == "1" and not PRODUCTION and not SANDBOX
SECRET_KEY = None if SANDBOX else secret("PORTFOLD_SECRET_KEY")
if PRODUCTION and (
    not SECRET_KEY
    or len(SECRET_KEY) < 50
    or len(set(SECRET_KEY)) < 5
    or SECRET_KEY.startswith("django-insecure-")
):
    raise ImproperlyConfigured("Set an independent random PORTFOLD_SECRET_KEY for production")
if not SECRET_KEY:
    keyfile = LOCAL_DIR / "django.key"
    if not keyfile.exists():
        with tempfile.NamedTemporaryFile(dir=LOCAL_DIR, mode="w") as candidate:
            candidate.write(secrets.token_urlsafe(56))
            candidate.flush()
            try:
                os.link(candidate.name, keyfile)
            except FileExistsError:
                pass
    SECRET_KEY = keyfile.read_text().strip()
    if not SECRET_KEY:
        raise ImproperlyConfigured("Empty local key file")

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "PORTFOLD_HOSTS", "" if PRODUCTION else "localhost,127.0.0.1,[::1]"
    ).split(",")
    if host.strip()
]
if PRODUCTION and (
    not ALLOWED_HOSTS or any("*" in host or host.startswith(".") for host in ALLOWED_HOSTS)
):
    raise ImproperlyConfigured("Set explicit PORTFOLD_HOSTS in production")
if SANDBOX:
    ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
ALLOW_SETUP = not PRODUCTION
TEST_ENV = os.environ.get("PORTFOLD_ENV") == "test"
AI_PROVIDER = "openai" if SANDBOX or TEST_ENV else os.environ.get("PORTFOLD_AI_PROVIDER", "openai")
if AI_PROVIDER not in ("openai", "bigmodel"):
    raise ImproperlyConfigured("Unknown PORTFOLD_AI_PROVIDER")
GLM_MODEL = "glm-5.3-flash"
LOCAL_GLM_AVAILABLE = local_glm.available
LOCAL_GLM_READ = local_glm.read
LOCAL_GLM = (
    AI_PROVIDER == "bigmodel"
    and os.environ.get("PORTFOLD_ENV") == "local"
    and os.environ.get("PORTFOLD_LOCAL_GLM") == "1"
)
GLM_API_KEY = secret("PORTFOLD_GLM_API_KEY") if AI_PROVIDER == "bigmodel" and not LOCAL_GLM else ""
AI_TRAINING_ONLY = AI_PROVIDER == "bigmodel" and (
    LOCAL_GLM or os.environ.get("PORTFOLD_GLM_TRAINING_ONLY", "1") != "0"
)
OPENAI_API_KEY = (
    "" if SANDBOX or TEST_ENV or AI_PROVIDER != "openai" else secret("PORTFOLD_OPENAI_API_KEY")
)
EVIDENCE_ROOT = "" if SANDBOX else os.environ.get("PORTFOLD_EVIDENCE_ROOT", "")
EVIDENCE_BUCKET = "" if SANDBOX else os.environ.get("PORTFOLD_EVIDENCE_BUCKET", "")
OPENAI_MODEL = os.environ.get("PORTFOLD_MODEL", "gpt-6.3-astra")
MODEL_TARIFFS = os.environ.get("PORTFOLD_MODEL_TARIFFS", "{}")
VISION_READER = LOCAL_DIR / "portfold-reader"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "ops",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.common.CommonMiddleware",
    "portfold.middleware.ServiceAccess",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "portfold.middleware.ResponseHeaders",
]
database_file = f"sqlite:///{LOCAL_DIR / 'portfold.sqlite3'}"
DATABASES = {
    "default": dj_database_url.parse(
        database_file if SANDBOX else os.environ.get("PORTFOLD_DATABASE_URL", database_file),
        conn_max_age=60,
        conn_health_checks=True,
    )
}
if not SANDBOX and os.environ.get("PORTFOLD_DATABASE_PASSWORD_FILE"):
    conn = DATABASES["default"]
    if conn["PASSWORD"] or "postgresql" not in conn["ENGINE"]:
        raise ImproperlyConfigured(
            "The database password file requires a PostgreSQL URL without a password."
        )
    conn["PASSWORD"] = secret("PORTFOLD_DATABASE_PASSWORD")
    if not conn["PASSWORD"]:
        raise ImproperlyConfigured("Empty PostgreSQL password file")
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):
    DATABASES["default"]["OPTIONS"] = {"timeout": 20, "transaction_mode": "IMMEDIATE"}
    if os.environ.get("PORTFOLD_TEST_DISK") == "1":
        DATABASES["default"]["TEST"] = {"NAME": str(LOCAL_DIR / f"test-{os.getpid()}.sqlite3")}
elif "postgresql" not in DATABASES["default"]["ENGINE"]:
    raise ImproperlyConfigured("Use a PostgreSQL or SQLite database")
if PRODUCTION and "postgresql" not in DATABASES["default"]["ENGINE"]:
    raise ImproperlyConfigured("Use PostgreSQL in production")

ROOT_URLCONF = "portfold.urls"
TEST_RUNNER = "portfold.verification.ProductRunner"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
TIME_ZONE = "Asia/Shanghai"
USE_TZ = True
LANGUAGE_CODE = "zh-hans"
LANGUAGES = [("zh-hans", "简体中文"), ("en", "English")]
STATIC_URL = "/assets/"
ASSETS = BASE_DIR / "web/dist/assets"
STATICFILES_DIRS = [ASSETS] if ASSETS.exists() else []
STATIC_ROOT = (
    LOCAL_DIR / "static"
    if SANDBOX
    else Path(os.environ.get("PORTFOLD_STATIC_ROOT", BASE_DIR / "staticfiles"))
)
if not PRODUCTION:
    STATIC_ROOT.mkdir(exist_ok=True)
WHITENOISE_USE_FINDERS = not PRODUCTION
WHITENOISE_MAX_AGE = 31536000
cookie_prefix = f"portfold_sandbox_{SANDBOX}" if SANDBOX else "portfold"
SESSION_COOKIE_NAME = cookie_prefix + "_session"
CSRF_COOKIE_NAME = cookie_prefix + "_csrf"
SESSION_COOKIE_AGE = 12 * 3600
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = PRODUCTION
CSRF_COOKIE_SECURE = PRODUCTION
SECURE_SSL_REDIRECT = PRODUCTION
SECURE_HSTS_SECONDS = 31536000 if PRODUCTION else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = PRODUCTION and os.environ.get("PORTFOLD_HSTS_SUBDOMAINS") == "1"
SECURE_HSTS_PRELOAD = (
    SECURE_HSTS_INCLUDE_SUBDOMAINS and os.environ.get("PORTFOLD_HSTS_PRELOAD") == "1"
)
if not SANDBOX and os.environ.get("PORTFOLD_TRUST_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "EXCEPTION_HANDLER": "ops.access.exception_handler",
    "DEFAULT_THROTTLE_RATES": {"ai": "30/minute", "intake": "60/minute"},
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 14 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
