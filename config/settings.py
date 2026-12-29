import mimetypes
import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Tiny .env loader, so there is no extra dependency to install.
_env = BASE_DIR / ".env"
if _env.exists():
    for _line in _env.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))


def _list(name, default=""):
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


ON_RAILWAY = any(os.environ.get(k) for k in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID"))
DEBUG = os.environ.get("DEBUG", "0" if ON_RAILWAY else "1") == "1"
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-key-not-for-production" if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Set SECRET_KEY when DEBUG=0.")
ALLOWED_HOSTS = _list("ALLOWED_HOSTS", "*" if DEBUG else "")
CSRF_TRUSTED_ORIGINS = _list("CSRF_TRUSTED_ORIGINS")
if ON_RAILWAY:
    ALLOWED_HOSTS.append(".up.railway.app")
if _domain := os.environ.get("RAILWAY_PUBLIC_DOMAIN"):  # Railway sets this when you generate a domain
    ALLOWED_HOSTS.append(_domain)
    CSRF_TRUSTED_ORIGINS.append(f"https://{_domain}")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "daphne",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "accounts",
    "study",
    "rooms",
    "live",
]
MIDDLEWARE = [
    "config.health.HealthMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "accounts.middleware.BanMiddleware",
    "accounts.middleware.PresenceMiddleware",
    "accounts.middleware.OnboardingMiddleware",
]
ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
# Live updates travel inside one server process. To run several replicas, add Redis and set REDIS_URL.
REDIS_URL = os.environ.get("REDIS_URL", "")
CHANNEL_LAYERS = {
    "default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}
    if REDIS_URL
    else {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}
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
                "study.context.app",
            ],
        },
    }
]
DATABASES = {
    "default": dj_database_url.parse(
        os.environ.get("DATABASE_URL") or f"sqlite:///{(BASE_DIR / 'db.sqlite3').as_posix()}",
        conn_max_age=0,
        conn_health_checks=True,
    )
}
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    # Shares a few open connections between requests. Supabase's free plan allows 15 in all.
    DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {"min_size": 1, "max_size": 7, "timeout": 20, "max_idle": 120}
else:
    DATABASES["default"].setdefault("OPTIONS", {})["timeout"] = 20
if ".supabase.co" in (DATABASES["default"].get("HOST") or ""):
    DATABASES["default"].setdefault("OPTIONS", {}).setdefault("sslmode", "require")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
LOGIN_URL = "join"
LOGIN_REDIRECT_URL = "home"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 90

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("TIME_ZONE", "Africa/Nairobi")
USE_TZ = True
USE_I18N = True

mimetypes.add_type("text/javascript", ".js", True)
mimetypes.add_type("text/javascript", ".mjs", True)
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}
# Uploads go to a private Supabase Storage bucket when these are set, or to MEDIA_ROOT when they are not.
SUPABASE = {k: os.environ.get(f"SUPABASE_{k}", "").strip()
            for k in ("S3_ENDPOINT", "S3_REGION", "S3_ACCESS_KEY", "S3_SECRET_KEY", "BUCKET")}
if any(SUPABASE.values()):
    _missing = [f"SUPABASE_{k}" for k, v in SUPABASE.items() if not v]
    if _missing:
        raise ImproperlyConfigured(f"Supabase storage is half set up. Missing: {', '.join(_missing)}")
    from botocore.config import Config

    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": SUPABASE["BUCKET"],
            "endpoint_url": SUPABASE["S3_ENDPOINT"],
            "region_name": SUPABASE["S3_REGION"],
            "access_key": SUPABASE["S3_ACCESS_KEY"],
            "secret_key": SUPABASE["S3_SECRET_KEY"],
            "default_acl": None,
            "file_overwrite": True,  # names are random UUIDs, so skip the "does it exist" request
            "client_config": Config(
                signature_version="s3v4", s3={"addressing_style": "path"}, connect_timeout=10, read_timeout=60,
                # Newer AWS checksum headers are not supported by every S3-compatible service.
                request_checksum_calculation="when_required", response_checksum_validation="when_required"),
        },
    }
if ON_RAILWAY and not (os.environ.get("DATABASE_URL") and SUPABASE["BUCKET"]):
    raise ImproperlyConfigured(
        "Set DATABASE_URL and the SUPABASE_* variables on Railway. Without them, every deploy would erase the data.")
# Uploads have no public URL: they are served by study.views.material_file to logged-in users.
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT") or BASE_DIR / "media")

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "1") == "1"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 7 if SECURE_SSL_REDIRECT else 0

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}

# ---- App knobs ----
APP_NAME = os.environ.get("APP_NAME", "SomaStreak")
CURRENCY = os.environ.get("CURRENCY", "KES")
MAX_UPLOAD_MB = 50       # per file, the most Supabase's free plan accepts
MAX_FILES_PER_MATERIAL = 100 # per post
BEAT_SECONDS = 15        # how often the reader pings the server
BEAT_MAX_GAP = 45        # a longer silence than this earns nothing
IDLE_SECONDS = 300       # no scroll/tap/key for this long pauses the timer
CHECK_EVERY = 5          # pages between checkpoints in the reader
PAGE_READ_SECONDS = 10   # a page counts as read after this long on screen

# The owner. This reg number logs in with a password and runs the site; everyone else keeps the quick login.
# The first password is stored scrambled. Once it's changed in the app, this line no longer matters.
OWNER_REG = os.environ.get("OWNER_REG", "CPE/3671/25")
OWNER_FIRST_PASSWORD = "pbkdf2_sha256$1000000$rXVnK1dtNaADWNvsPjnJBF$Bbrz/+qhGVo2k+1gFZYSRKIyL9IL2Pw3gt+iMTv+PpE="

# The AI helper. Everything works without a key: "Ask" hides and quizzes use questions written by students.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
# Tried in order, so a retired or used-up model doesn't break the app.
GEMINI_MODELS = _list("GEMINI_MODELS", "gemini-flash-latest,gemini-flash-lite-latest,gemini-3.5-flash-lite,gemini-3.1-flash-lite")
ASK_PER_DAY = int(os.environ.get("ASK_PER_DAY", "15"))  # questions per student
QUIZ_SETS_PER_DAY = int(os.environ.get("QUIZ_SETS_PER_DAY", "10"))  # sets of brand new quiz questions one student can trigger
GOTO_PER_DAY = int(os.environ.get("GOTO_PER_DAY", "25"))  # new pages per student the AI looks at for "Go to"
REPORTS_TO_HIDE = 3      # reports from this many students hide a material until admin review
