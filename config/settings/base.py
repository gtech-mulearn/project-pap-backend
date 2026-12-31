"""Shared settings. Everything secret or environment-specific comes from the environment.

Environment modules (dev, test, staging, prod) import from here and override.
"""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str | None = None) -> str:
    """Read a required env var; fail loudly at start-up if it is missing."""
    value = os.environ.get(name, default)
    if value is None:
        raise ImproperlyConfigured(f"Environment variable {name} is not set")
    return value


def env_bool(name: str, default: bool = False) -> bool:
    return env(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


# ------------------------------------------------------------------ core
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

# Interim statement that the data was checked offline (see pap/api/common/facts.py). Empty
# means every value without a platform confirmation shows the "?". Never set it in production
# unless the project lead has put the same statement in writing. The dev server sets it on
# purpose while it is in the test phase (owner decision, 22 Dec 2026).
INTERIM_VERIFIED_NOTE = env("PAP_INTERIM_VERIFIED_NOTE", "")
# Public site that serves the portrait files (person_current.photo_file is the file name).
# Empty means no portrait links are returned.
MEDIA_BASE_URL = env("PAP_MEDIA_BASE_URL", "").rstrip("/")
# Our own street background for the map: the address of one PMTiles file. Empty = admins cannot
# choose it in the console (pap/api/maps/config.py).
MAP_TILES_URL = env("PAP_MAP_TILES_URL", "")

PAP_APPS = [
    "pap.common",
    "pap.db",
    "pap.ingest",
    "pap.api",
    "pap.accounts",
    "pap.reader",
]

INSTALLED_APPS = [
    # Only because djangorestframework-simplejwt and Django's password tools import their
    # models. Their tables are never created or read (migrations are off; staff accounts
    # live in "user" and user_credential, see pap/accounts/).
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    *PAP_APPS,
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "pap.api.middleware.public_cors",
    "pap.api.middleware.refuse_zero_characters",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
# A refused cross-site POST answers in the standard JSON shape, not Django's HTML page.
CSRF_FAILURE_VIEW = "pap.util.response.handle_csrf_failure"

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ------------------------------------------------------------------ database
# PostgreSQL is an EXTERNAL database: the schema lives in database/ as SQL scripts.
# Django never creates or alters tables, so migrations are switched off for every app.
# Hosted Celery runs the P0 heartbeat with Redis access alone.
# PostgreSQL compiles the plan of a query it expects to be long ("JIT"). Ours are short: on the
# dev server, compiling took 0.2 s of a 0.24 s query (issue #104).
NO_JIT = "-c jit=off"

DATABASES = {}
if env("PAP_PROCESS", "web") != "celery":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": env("POSTGRES_HOST", "localhost"),
            "PORT": env("POSTGRES_PORT", "5432"),
            "NAME": env("POSTGRES_DB", "pap"),
            "USER": env("POSTGRES_USER", "pap"),
            "PASSWORD": env("POSTGRES_PASSWORD"),
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {
                "application_name": "pap",
                "connect_timeout": 3,
                "options": NO_JIT,
            },
        }
    }


def with_logins(databases: dict[str, Any]) -> dict[str, Any]:
    """Add the write-capable `importer` alias and the `reader` alias when their logins are set.

    `reader` (alter 0025, reader_intake) can write only reader accounts, ratings and messages;
    only pap/reader/ uses it.

    The public and staff APIs run in one process (owner decision, 22 Dec 2026). Public code
    reads through the read-only `default` alias; only /staff/v1/ uses this one, and every
    address there needs a signed-in staff member with the right role (both are tested in
    pap/staff/tests/test_permissions.py)."""
    for alias, prefix in (("importer", "POSTGRES_IMPORTER"), ("reader", "POSTGRES_READER")):
        user = env(f"{prefix}_USER", "")
        if databases and user:
            default = databases["default"]
            databases[alias] = {
                **default,
                "USER": user,
                "PASSWORD": env(f"{prefix}_PASSWORD"),
                "CONN_MAX_AGE": 0,
                "OPTIONS": {**default.get("OPTIONS", {}), "application_name": f"pap-{alias}"},
            }
    return databases


DATABASES = with_logins(DATABASES)

# Upload of the v2 collection template from the website (POST /staff/v1/collection-uploads
# and .../check). No sign-in (owner decision, 16 Dec 2026). Off (503) unless the database
# alias exists, which needs POSTGRES_IMPORTER_USER: the limited login staff_edit (alter
# 0027), never the database manager. Browsers on these origins may call it (comma separated;
# "*" is ignored: list the console's address). Empty: no browser on another site may.
UPLOAD_DATABASE = env("PAP_UPLOAD_DATABASE", "importer")
UPLOAD_ALLOWED_ORIGINS = [o for o in env_list("PAP_UPLOAD_ALLOWED_ORIGINS", "") if o != "*"]

# Staff edit API (/staff/v1/kinds, /staff/v1/records/...): correct, clear, withdraw and
# restore records. No sign-in yet (owner decision, 16 Dec 2026), so it is OFF (503) unless
# PAP_STAFF_EDITS_ENABLED is set; set it only on the dev server until sign-in exists. Writes
# go through the same write-capable alias as uploads.
STAFF_EDITS_ENABLED = env_bool("PAP_STAFF_EDITS_ENABLED", False)
STAFF_EDIT_DATABASE = env("PAP_STAFF_EDIT_DATABASE", UPLOAD_DATABASE)
STAFF_ALLOWED_ORIGINS = [
    o for o in env_list("PAP_STAFF_ALLOWED_ORIGINS", ",".join(UPLOAD_ALLOWED_ORIGINS)) if o != "*"
]

# Files sent through the staff API, kept on the server's own disk for now (owner decision,
# 17 Dec 2026; object storage later, behind the same pap/staff/storage.py). Each file is
# stored once under its SHA-256 (rule 2). MEDIA_DIR is public: the media site serves it
# read-only (images; MEDIA_BASE_URL is its address). ARCHIVE_DIR is private: uploaded
# source documents, never listed or served. Empty means that upload answers 503.
MEDIA_DIR = env("PAP_MEDIA_DIR", "")
ARCHIVE_DIR = env("PAP_ARCHIVE_DIR", "")
# Spreadsheets an admin may load from the console (pap/staff/live/): `code|Name|https://address`
# entries separated by `;`. A Google Sheet must be shared as "Anyone with the link: Viewer".
# Empty = none connected. Only this setting names an address; a request never does.
LIVE_SHEETS = env("PAP_LIVE_SHEETS", "")
# Previews are kept here as files, never in the database (default: in the private archive).
LIVE_IMPORT_DIR = env(
    "PAP_LIVE_IMPORT_DIR", str(Path(ARCHIVE_DIR) / "live-imports") if ARCHIVE_DIR else ""
)
LIVE_IMPORT_THREADS = True  # off in tests: the job then runs inside the request
# The licence of the open data releases (pap/api/releases/). Empty = not decided, and
# `manage.py build_release` refuses to publish.
RELEASE_LICENCE = env("PAP_RELEASE_LICENCE", "")
# Largest source document staff may upload, in MB (owner decision, 20 Dec 2026: 10 MB, or
# lower). Kept on the server's disk in ARCHIVE_DIR until object storage replaces storage.py.
MAX_DOCUMENT_MB = int(env("PAP_MAX_DOCUMENT_MB", "10"))
if not 1 <= MAX_DOCUMENT_MB <= 10:
    raise ImproperlyConfigured("PAP_MAX_DOCUMENT_MB is a whole number from 1 to 10")

# ------------------------------------------------------------------ staff sign-in
# Staff sign in with a password and get short-lived JSON Web Tokens (pap/accounts/). No
# sign-up: the database manager runs `manage.py create_admin` once; admins add everyone else.
# Sign-in reads and writes "user", user_credential, user_session and auth_event through
# this database alias (the public login pap_read cannot read them). Missing alias or an
# empty PAP_JWT_SIGNING_KEY: every staff address answers 503.
AUTH_DATABASE = env("PAP_AUTH_DATABASE", STAFF_EDIT_DATABASE)
# At least 32 characters, different from DJANGO_SECRET_KEY. Changing it signs everyone out.
JWT_SIGNING_KEY = env("PAP_JWT_SIGNING_KEY", "")
# Fernet key (base64, 32 bytes) that encrypts authenticator-app secrets in user_credential.
# Changing it voids every enrolment (admins then reset 2FA). Empty: 2FA cannot be set up,
# so roles that need 2FA (admin, editor) cannot get past sign-in.
MFA_KEY = env("PAP_MFA_KEY", "")
# The refresh token travels only in an httpOnly cookie limited to /staff/v1/auth/.
AUTH_COOKIE_SECURE = env_bool("PAP_AUTH_COOKIE_SECURE", True)
AUTH_COOKIE_SAMESITE = env("PAP_AUTH_COOKIE_SAMESITE", "Strict")
# Browsers on these origins may sign in and refresh (the cookie is sent with credentials,
# so "*" is never honoured here: list each console origin).
AUTH_ALLOWED_ORIGINS = [
    o for o in env_list("PAP_AUTH_ALLOWED_ORIGINS", ",".join(STAFF_ALLOWED_ORIGINS)) if o != "*"
]
ACCESS_TOKEN_MINUTES = int(env("PAP_ACCESS_TOKEN_MINUTES", "10"))
SESSION_HOURS = int(env("PAP_SESSION_HOURS", "12"))

# ------------------------------------------------------------------ readers
# Ratings of works and private messages from the public (pap/reader/, /api/v1/reader/). Off (503)
# unless PAP_READER_ENABLED is set; admins then switch each part on or off in the console.
READER_ENABLED = env_bool("PAP_READER_ENABLED", False)
READER_DATABASE = env("PAP_READER_DATABASE", "reader")
# Fernet key that encrypts readers' emails and keys the hashes of emails, phones and codes.
# Changing it loses every reader account. Different from PAP_MFA_KEY.
READER_KEY = env("PAP_READER_KEY", "")
# The website calls /api/v1/reader/ from its own server, so every reader would share one rate
# limit. With this shared secret (32+ characters) the site also names the reader's address.
# The staff console uses the same key for the sign-in limits (pap/accounts/throttles.py).
READER_PROXY_KEY = env("PAP_READER_PROXY_KEY", "")
READER_COOKIE_SECURE = env_bool("PAP_READER_COOKIE_SECURE", True)
# Most codes sent in 24 hours, over all readers: the email plan's limit, and the SMS bill.
READER_DAILY_EMAILS = int(env("PAP_READER_DAILY_EMAILS", "250"))
READER_DAILY_SMS = int(env("PAP_READER_DAILY_SMS", "200"))
# Where `clean_readers --daily` notes its last good run (inside its own container).
CLEANER_STAMP_FILE = env("PAP_CLEANER_STAMP_FILE", "/tmp/pap-cleaner")  # noqa: S108

# Email (codes and replies). Nobody reads the sender address; messages say so.
EMAIL_BACKEND = env("PAP_EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = env("PAP_EMAIL_HOST", "")
EMAIL_PORT = int(env("PAP_EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("PAP_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = env("PAP_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = env_bool("PAP_EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 8  # seconds: a slow provider must not hold the web workers
DEFAULT_FROM_EMAIL = env("PAP_EMAIL_FROM", "noreply@localhost")
# Text messages: dotted path of a function send(phone, code) of the chosen provider. Empty
# (no provider yet): the phone switch cannot be turned on.
SMS_BACKEND = env("PAP_SMS_BACKEND", "")

SIMPLE_JWT = {
    "ALGORITHM": "HS256",
    # A placeholder keeps simplejwt importable when the key is unset; pap/accounts refuses
    # to sign or accept any token until PAP_JWT_SIGNING_KEY is set.
    "SIGNING_KEY": JWT_SIGNING_KEY or "unset-sign-in-is-off",
    "ISSUER": "pap-staff",
    "AUDIENCE": "pap-staff",
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=ACCESS_TOKEN_MINUTES),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=SESSION_HOURS),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
    "UPDATE_LAST_LOGIN": False,
    "LEEWAY": 0,
}

# Argon2id first; Django re-hashes an older format at the next sign-in.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("username", "display_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


class DisableMigrations(dict[str, None]):
    """Answer `None` (no migrations module) for every app label."""

    def __contains__(self, item: object) -> bool:
        return True

    def __getitem__(self, item: str) -> None:
        return None


MIGRATION_MODULES = DisableMigrations()
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ------------------------------------------------------------------ i18n
# Text content is stored as {bcp47: text} maps (rule 8).
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("ml", "Malayalam")]
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# ------------------------------------------------------------------ REST framework
# The public API is read-only and keyless (doc 6).
REST_FRAMEWORK = {
    # Every reply (data, errors, health probes) has the same eight keys: pap/util/response.py.
    "DEFAULT_RENDERER_CLASSES": ["pap.util.response.ApiRenderer"],
    "EXCEPTION_HANDLER": "pap.util.response.api_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "pap.api.common.pagination.ApiPagination",
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_THROTTLE_RATES": {
        "reports": "10/hour",
        "uploads": "60/hour",
        "staff_edits": "600/hour",
        # Sign-in steps (password, 2FA code) per connection and per account name.
        "sign_in": "10/minute",
        "sign_in_account": "20/hour",
        # Renewing a session, per visitor. Loose: until the console names its visitors
        # (X-Pap-Client-Address) all signed-in staff share one address.
        "session_refresh": "120/minute",
        # Readers (/api/v1/reader/), per connection. Mobile networks share addresses between many
        # people, so these are loose; the limits per email, phone and reader are the tight ones.
        "reader_codes": "60/hour",
        "reader_writes": "300/hour",
    },
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

# ------------------------------------------------------------------ Redis / Celery
REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = None  # tasks record their outcomes in the DB, not in Celery
CELERY_TASK_ACKS_LATE = True  # flows are idempotent, so a re-delivered task is safe
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    # Proves the beat -> broker -> worker path end to end; read by `manage.py healthcheck beat`.
    "pap-heartbeat": {"task": "pap.common.tasks.heartbeat", "schedule": 30.0},
}

# ------------------------------------------------------------------ logging (structured JSON)
LOG_LEVEL = env("LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "pap.common.logging.json_formatter"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
