"""Container health checks: `python manage.py healthcheck web|beat|cleaner`.

Exit code 0 = healthy, 1 = unhealthy. Used by compose.yaml healthchecks.
The worker uses `celery inspect ping` instead (see compose.yaml).
"""

from __future__ import annotations

import urllib.request
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.common.constants import MAX_CLEANER_AGE_SECONDS, MAX_HEARTBEAT_AGE_SECONDS
from pap.common.health import cleaner_age_seconds, heartbeat_age_seconds


class Command(BaseCommand):
    help = "Exit 0 if the named component is healthy."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("component", choices=["web", "beat", "cleaner"])
        parser.add_argument("--url", default="http://127.0.0.1:8000/health/ready/")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["component"] == "web":
            self._check_web(options["url"])
        elif options["component"] == "beat":
            self._check_beat()
        else:
            self._check_cleaner()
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

    def _check_cleaner(self) -> None:
        age = cleaner_age_seconds()
        if age is None:
            raise CommandError("cleaner unhealthy: readers' details were not cleaned yet")
        if age > MAX_CLEANER_AGE_SECONDS:
            raise CommandError(f"cleaner unhealthy: last run {age / 3600:.0f}h ago")
        self.stdout.write(f"last run {age / 3600:.1f}h ago")
