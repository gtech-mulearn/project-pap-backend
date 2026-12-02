"""Container health checks: `python manage.py healthcheck web|beat`.

Exit code 0 = healthy, 1 = unhealthy. Used by compose.yaml healthchecks.
The worker uses `celery inspect ping` instead (see compose.yaml).
"""

from __future__ import annotations

import urllib.request
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.common.health import heartbeat_age_seconds

# beat schedules the heartbeat every 30 s; allow a few misses before calling it unhealthy.
MAX_HEARTBEAT_AGE_SECONDS = 120


class Command(BaseCommand):
    help = "Exit 0 if the named component is healthy."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("component", choices=["web", "beat"])
        parser.add_argument("--url", default="http://127.0.0.1:8000/health/ready/")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["component"] == "web":
            self._check_web(options["url"])
        else:
            self._check_beat()
        self.stdout.write("healthy")

    def _check_web(self, url: str) -> None:
        if not url.startswith(("http://", "https://")):
            raise CommandError("url must be http(s)")
        try:
            with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 (scheme checked)
                if response.status != 200:
                    raise CommandError(f"web unhealthy: HTTP {response.status}")
        except OSError as exc:
            raise CommandError(f"web unhealthy: {exc}") from exc

    def _check_beat(self) -> None:
        age = heartbeat_age_seconds()
        if age is None:
            raise CommandError("beat unhealthy: no heartbeat recorded yet")
        if age > MAX_HEARTBEAT_AGE_SECONDS:
            raise CommandError(f"beat unhealthy: last heartbeat {age:.0f}s ago")
