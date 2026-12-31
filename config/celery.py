"""Celery app shared by the worker and beat processes."""

from __future__ import annotations

import os

from celery import Celery
from celery.signals import heartbeat_sent, setup_logging

from pap.common.constants import WORKER_STAMP_FILE
from pap.common.probe import write_stamp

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


@heartbeat_sent.connect
def _worker_is_alive(**_: object) -> None:
    """Every sign of life the worker sends (each 2 s, only while it is connected to Redis) also
    notes the time in a file, which the container's health check reads (pap/common/probe.py)."""
    write_stamp(WORKER_STAMP_FILE)
