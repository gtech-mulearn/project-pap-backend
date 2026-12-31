"""pytest and CI.

Tests run against a PostgreSQL database built from the alters or database/dev.sql,
never one created by Django. See tests/conftest.py.
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-secret")
os.environ.setdefault("POSTGRES_PASSWORD", "pap")
# Throwaway sign-in keys for tests only (pap/accounts/).
os.environ.setdefault("PAP_JWT_SIGNING_KEY", "test-only-jwt-signing-key-not-secret-0123456789")
os.environ.setdefault("PAP_MFA_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=")
os.environ.setdefault("PAP_READER_KEY", "MTExMTExMTExMTExMTExMTExMTExMTExMTExMTExMTE=")
os.environ.setdefault("PAP_READER_DATABASE", "default")
os.environ.setdefault("PAP_READER_ENABLED", "true")
os.environ.setdefault("PAP_AUTH_DATABASE", "default")
os.environ.setdefault("PAP_AUTH_ALLOWED_ORIGINS", "https://console.example.org")

from .base import *  # noqa: F403
from .base import DATABASES, env

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
DATABASES = {
    "default": {
        **DATABASES["default"],
        "NAME": env("POSTGRES_TEST_DB", "pap_test"),
        "CONN_MAX_AGE": 0,
    }
}
CELERY_TASK_ALWAYS_EAGER = True
LIVE_IMPORT_THREADS = False
