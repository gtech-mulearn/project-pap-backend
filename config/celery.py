"""Celery app shared by the worker and beat processes."""

from __future__ import annotations

import os

from celery import Celery
from celery.signals import setup_logging

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("pap")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@setup_logging.connect
def _use_django_logging(**_: object) -> None:
    """Keep Celery from replacing Django's structured logging config."""
    from logging.config import dictConfig

    from django.conf import settings

    from pap.common.logging import configure_structlog

    dictConfig(settings.LOGGING)
    configure_structlog()
