"""Health probes.

- /health/        liveness: the process answers. No dependencies, so a DB outage
                  does not make the orchestrator restart healthy web containers.
- /health/ready/  readiness: the API's database answers. Celery checks Redis separately.

Neither endpoint reveals versions, hosts or error text.
"""

from __future__ import annotations

import logging
import time

import redis
from django.conf import settings
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)

HEARTBEAT_KEY = "pap:heartbeat:beat"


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


@never_cache
@require_GET
def live(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


@never_cache
@require_GET
def ready(request: HttpRequest) -> JsonResponse:
    healthy = check_database()
    return JsonResponse(
        {"status": "ok" if healthy else "unavailable", "checks": {"database": healthy}},
        status=200 if healthy else 503,
    )
