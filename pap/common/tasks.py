"""Platform tasks shared by every app."""

from __future__ import annotations

import time

from celery import shared_task

from pap.common.health import HEARTBEAT_KEY, redis_client

HEARTBEAT_TTL_SECONDS = 600


@shared_task(name="pap.common.tasks.heartbeat", ignore_result=True)
def heartbeat() -> None:
    """Scheduled by beat, run by a worker: proves the beat -> Redis -> worker path works."""
    redis_client().set(HEARTBEAT_KEY, str(time.time()), ex=HEARTBEAT_TTL_SECONDS)
