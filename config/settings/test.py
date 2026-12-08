"""pytest and CI.

Tests run against a PostgreSQL database built from the alters or database/dev.sql,
never one created by Django. See tests/conftest.py.
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-secret")
os.environ.setdefault("POSTGRES_PASSWORD", "pap")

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
