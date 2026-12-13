"""
ECOSMART RWANDA – Django settings.

Every deploy-specific value is read from environment variables (see .env.example).
Development defaults are safe for local use only; production requires
DJANGO_DEBUG=False and an explicit DJANGO_SECRET_KEY.
"""
import os
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

try:  # python-dotenv is optional at runtime
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent.parent
if load_dotenv:
    load_dotenv(BASE_DIR / ".env")


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name, default):
    value = os.environ.get(name)
    return int(value) if value not in (None, "") else default


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", True)
SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG=False")
    SECRET_KEY = "dev-only-insecure-key-change-me-0123456789abcdef"  # noqa: S105 – development fallback only

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,10.0.2.2")
if DEBUG and env_bool("DJANGO_DEV_ALLOW_LAN", True):
    # Development only: a phone on the same Wi-Fi reaches the server through the PC's LAN
    # IP (e.g. http://192.168.1.20:8000). That IP changes per network, so accept any host
    # in DEBUG; production (DEBUG=False) always uses the explicit list above.
    ALLOWED_HOSTS = ["*"]
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")
# Browser origins allowed to call /api/ from another domain (hosted Flutter web app), exact match
CORS_ALLOWED_ORIGINS = [o.rstrip("/") for o in env_list("CORS_ALLOWED_ORIGINS", "")]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "drf_spectacular",
    # ECOSMART apps
    "apps.core",
    "apps.accounts",
    "apps.locations",
    "apps.zones",
    "apps.households",
    "apps.bins",
    "apps.iot",
    "apps.collections.apps.CollectionsConfig",
    "apps.transfers",
    "apps.vehicles",
    "apps.notifications",
    "apps.complaints",
    "apps.audit",
    "apps.reports",
    "apps.billing",
    "apps.dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.core.middleware.DevCorsMiddleware",  # DEBUG only: lets the Flutter web build call the API
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.audit.middleware.AuditContextMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.dashboard.context_processors.navigation",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------- database
DB_ENGINE = env("DB_ENGINE", "sqlite").lower()
if DB_ENGINE in {"postgres", "postgresql"}:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("DB_NAME", "ecosmart"),
            "USER": env("DB_USER", "ecosmart"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "localhost"),
            "PORT": env("DB_PORT", "5432"),
            "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
            "OPTIONS": {"sslmode": env("DB_SSLMODE", "prefer")},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / env("SQLITE_NAME", "db.sqlite3"),
            # WAL: readers never block the writer (background scheduler / continuous sensor simulation),
            # NORMAL sync avoids a disk flush on every commit. IMMEDIATE avoids "database is locked"
            # errors when two threads upgrade from reading to writing at the same time.
            "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE",
                        "init_command": "PRAGMA journal_mode=WAL;PRAGMA synchronous=NORMAL"},
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("DJANGO_TIME_ZONE", "Africa/Kigali")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

LOGIN_URL = "dashboard:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "dashboard:login"

# ---------------------------------------------------------------- REST API
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", "60/min"),
        "user": env("THROTTLE_USER", "600/min"),
        "login": env("THROTTLE_LOGIN", "10/min"),
        "device": env("THROTTLE_DEVICE", "240/min"),
    },
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 30)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env_int("JWT_REFRESH_DAYS", 7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "ECOSMART RWANDA API",
    "DESCRIPTION": "Smart IoT-based waste collection and management platform.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

# ---------------------------------------------------------------- MQTT / IoT
MQTT = {
    "HOST": env("MQTT_HOST", "localhost"),
    "PORT": env_int("MQTT_PORT", 1883),
    "USERNAME": env("MQTT_USERNAME", ""),
    "PASSWORD": env("MQTT_PASSWORD", ""),
    "CLIENT_ID": env("MQTT_CLIENT_ID", "ecosmart-backend"),
    "USE_TLS": env_bool("MQTT_USE_TLS", False),
    "CA_CERTS": env("MQTT_CA_CERTS", ""),
    "KEEPALIVE": env_int("MQTT_KEEPALIVE", 60),
    "TOPIC_PREFIX": env("MQTT_TOPIC_PREFIX", "ecosmart"),
    "QOS": env_int("MQTT_QOS", 1),
}
if not DEBUG and not MQTT["USE_TLS"] and not env_bool("MQTT_ALLOW_INSECURE", False):
    # Prompt §9/§22: TLS is mandatory for production MQTT.
    raise ImproperlyConfigured("MQTT_USE_TLS must be enabled in production (or set MQTT_ALLOW_INSECURE=True explicitly).")

# ---------------------------------------------------------------- notifications
FCM_CREDENTIALS_FILE = env("FCM_CREDENTIALS_FILE", "")  # service-account JSON path, never committed
FCM_ENABLED = bool(FCM_CREDENTIALS_FILE)
EMAIL_NOTIFICATIONS_ENABLED = env_bool("EMAIL_NOTIFICATIONS_ENABLED", False)
# E-mail (password-reset codes, optional notifications).
#  - BREVO_API_KEY set: sent through Brevo's HTTPS API (works on Render, which blocks SMTP on free plans).
#    DEFAULT_FROM_EMAIL must be a sender verified in Brevo.
#  - else EMAIL_HOST_USER + EMAIL_HOST_PASSWORD set: SMTP (default host: Gmail, use an *App password*).
#  - else: mails are printed in the runserver console (development).
BREVO_API_KEY = env("BREVO_API_KEY", "").strip()
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "").replace(" ", "")  # Gmail shows app passwords in groups of 4
EMAIL_BACKEND = env("EMAIL_BACKEND") or (
    "apps.core.email_backends.BrevoEmailBackend" if BREVO_API_KEY
    else "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST_USER and EMAIL_HOST_PASSWORD
    else "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = env("EMAIL_HOST") or "smtp.gmail.com"
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", EMAIL_PORT != 465)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", EMAIL_PORT == 465)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 20)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL") or (
    f"ECOSMART RWANDA <{EMAIL_HOST_USER}>" if EMAIL_HOST_USER else "ECOSMART RWANDA <no-reply@ecosmart.local>"
)
FRONTEND_PASSWORD_RESET_URL = env("FRONTEND_PASSWORD_RESET_URL", "")
PASSWORD_RESET_CODE_MINUTES = env_int("PASSWORD_RESET_CODE_MINUTES", 15)
# After a collection / truck pickup the bin's IoT node gets a BIN_EMPTIED command (simulators reset their level).
MQTT_COMMANDS_ON_COLLECTION = env_bool("MQTT_COMMANDS_ON_COLLECTION", True)
BILLING_GATEWAY = env("BILLING_GATEWAY", "simulated")  # mobile-money provider, see apps/billing/gateway.py

# ---------------------------------------------------------------- security
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False  # dashboard JS reads the token for fetch() calls
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "loggers": {
        "ecosmart": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO"), "propagate": False},
        "django": {"handlers": ["console"], "level": "WARNING"},
    },
}

# Fast hashing for the automated test-suite only.
import sys  # noqa: E402

if "test" in sys.argv:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    # settings are cached for 30 s: a per-process cache would leak overrides between tests
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
    REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"] = ()
    MQTT_COMMANDS_ON_COLLECTION = False  # no broker in tests
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

SPECTACULAR_SETTINGS["ENUM_NAME_OVERRIDES"] = {
    "BinStatusEnum": "apps.bins.models.BinStatus",
    "WasteTypeEnum": "apps.bins.models.WasteType",
    "CollectionRequestStatusEnum": "apps.collections.models.CollectionRequest.Status",
    "MainBinRequestStatusEnum": "apps.collections.models.MainBinCollectionRequest.Status",
    "VehicleStatusEnum": "apps.vehicles.models.Vehicle.Status",
    "ZoneStatusEnum": "apps.zones.models.Zone.Status",
    "HouseholdStatusEnum": "apps.households.models.Household.Status",
    "ComplaintStatusEnum": "apps.complaints.models.Complaint.Status",
    "CollectionTaskStatusEnum": "apps.collections.models.CollectionTask.Status",
    "RoleEnum": "apps.accounts.models.Role",
}
