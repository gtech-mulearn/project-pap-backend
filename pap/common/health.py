"""Health probes.

- /health/        liveness: the process answers. No dependencies, so a DB outage
                  does not make the orchestrator restart healthy web containers.
- /health/ready/  readiness: the API's database answers. Celery checks Redis separately.

Neither endpoint reveals versions, hosts or error text.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import redis
from django.conf import settings
from django.db import connection
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.common.constants import HEARTBEAT_KEY
from pap.util.constants import NO_STORE
from pap.util.response import unavailable

logger = logging.getLogger(__name__)


def redis_client() -> redis.Redis:
    # decode_responses: values come back as str, keeping the sync client's types simple.
    return redis.Redis.from_url(
        settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2, decode_responses=True
    )


def check_database() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return bool(cursor.fetchone() == (1,))
    except Exception:
        logger.exception("health: database check failed")
        return False


def heartbeat_age_seconds() -> float | None:
    """Seconds since the beat -> worker heartbeat last ran, or None if never/unreachable."""
    try:
        raw: str | None = redis_client().get(HEARTBEAT_KEY)  # type: ignore[assignment]
    except Exception:
        logger.exception("health: heartbeat read failed")
        return None
    if raw is None:
        return None
    return time.time() - float(raw)


def note_cleaner_run() -> None:
    """Remember that the daily clean-up of readers has just finished. The file lives in the
    cleaner's own container; a new container runs the clean-up as soon as it starts."""
    Path(settings.CLEANER_STAMP_FILE).write_text(str(time.time()), encoding="ascii")


def cleaner_age_seconds() -> float | None:
    """Seconds since the last good clean-up, or None if there was none in this container."""
    try:
        return time.time() - float(Path(settings.CLEANER_STAMP_FILE).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None


class HealthView(APIView):
    """Probes are never cached and need no sign-in; wrong methods get the standard 405."""

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = NO_STORE
        return response


class LiveView(HealthView):
    def get(self, request: Request) -> Response:
        return Response({"status": "ok"})


class ReadyView(HealthView):
    def get(self, request: Request) -> Response:
        checks = {"database": check_database()}
        if not all(checks.values()):
            raise unavailable("Not ready: a dependency is not answering.", {"checks": checks})
        return Response({"status": "ok", "checks": checks})


live = LiveView.as_view()
ready = ReadyView.as_view()
