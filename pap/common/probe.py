"""Container health checks: `python -m pap.common.probe web|worker|beat|cleaner`.

Exit code 0 = healthy, 1 = unhealthy. Docker runs these every few seconds for as long as the
server is up, so this module must stay light: it never loads Django or Celery (loading them
kept a two-core server busy). Only the standard library, the Redis client and our constants.

- web      the API answers and reaches its database (/health/ready/)
- worker   the worker's own loop still runs and is connected (it stamps a file, config/celery.py)
- beat     a scheduled task went through Redis and a worker in the last two minutes
- cleaner  the daily clean-up of readers' details has worked in this container
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from pap.common.constants import (
    CLEANER_STAMP_FILE,
    HEARTBEAT_KEY,
    MAX_CLEANER_AGE_SECONDS,
    MAX_HEARTBEAT_AGE_SECONDS,
    MAX_WORKER_AGE_SECONDS,
    WORKER_STAMP_FILE,
)

WEB_ADDRESS = ("127.0.0.1", 8000)
READY_PATH = "/health/ready/"


class Unhealthy(Exception):
    """The component does not work; the text says why."""


def write_stamp(path: str) -> None:
    """Note the time in a file. Written beside it first, so a reader never sees half a file."""
    part = Path(f"{path}.part")
    part.write_text(str(time.time()), encoding="ascii")
    part.replace(path)


def stamp_age_seconds(path: str) -> float | None:
    """Seconds since the time noted in the file, or None if there is none."""
    try:
        return time.time() - float(Path(path).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None


def heartbeat_age_seconds() -> float | None:
    """Seconds since the beat -> worker heartbeat last ran, or None if it never did."""
    import redis  # only the beat check needs it

    client = redis.Redis.from_url(
        os.environ.get("REDIS_URL") or "redis://localhost:6379/0",
        socket_connect_timeout=2,
        socket_timeout=2,
        decode_responses=True,
    )
    try:
        raw = client.get(HEARTBEAT_KEY)
    except redis.RedisError as exc:
        raise Unhealthy(f"Redis does not answer ({type(exc).__name__})") from exc
    return None if raw is None else time.time() - float(str(raw))


def check_web() -> str:
    connection = HTTPConnection(*WEB_ADDRESS, timeout=5)
    try:
        connection.request("GET", READY_PATH)
        status = connection.getresponse().status
    except (OSError, HTTPException) as exc:
        raise Unhealthy(f"no answer ({type(exc).__name__})") from exc
    finally:
        connection.close()
    if status != 200:
        raise Unhealthy(f"HTTP {status}")
    return "ready"


def check_worker() -> str:
    age = stamp_age_seconds(WORKER_STAMP_FILE)
    if age is None:
        raise Unhealthy("the worker has not started yet")
    if age > MAX_WORKER_AGE_SECONDS:
        raise Unhealthy(f"last sign of life {age:.0f}s ago")
    return f"last sign of life {age:.0f}s ago"


def check_beat() -> str:
    age = heartbeat_age_seconds()
    if age is None:
        raise Unhealthy("no heartbeat recorded yet")
    if age > MAX_HEARTBEAT_AGE_SECONDS:
        raise Unhealthy(f"last heartbeat {age:.0f}s ago")
    return f"last heartbeat {age:.0f}s ago"


def check_cleaner() -> str:
    age = stamp_age_seconds(os.environ.get("PAP_CLEANER_STAMP_FILE") or CLEANER_STAMP_FILE)
    if age is None:
        raise Unhealthy("readers' details were not cleaned yet")
    if age > MAX_CLEANER_AGE_SECONDS:
        raise Unhealthy(f"last run {age / 3600:.0f}h ago")
    return f"last run {age / 3600:.1f}h ago"


CHECKS: dict[str, Callable[[], str]] = {
    "web": check_web,
    "worker": check_worker,
    "beat": check_beat,
    "cleaner": check_cleaner,
}


def main(arguments: list[str]) -> int:
    if len(arguments) != 1 or arguments[0] not in CHECKS:
        sys.stderr.write(f"usage: python -m pap.common.probe {'|'.join(CHECKS)}\n")
        return 1
    [name] = arguments
    try:
        said = CHECKS[name]()
    except Unhealthy as exc:
        sys.stderr.write(f"{name} unhealthy: {exc}\n")
        return 1
    sys.stdout.write(f"{name} healthy: {said}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
