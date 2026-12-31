"""`python manage.py clean_readers`: delete old codes, ended sessions and unused accounts.

`--daily` keeps running and does it once a day: the `cleaner` service of the hosted stack
(compose.dev-server.yaml) runs this, because the hosted Celery has no database access. A failed
run is logged as an error (an alert when Sentry is set) and tried again after an hour, or after
20 seconds until the first run has worked, because the deploy waits for that one. It also runs
while the reader API is switched off, if the server has the reader login. Each good run is noted
in a file, and `python -m pap.common.probe cleaner` reports its age.
Safe to run again at any time. The log has counts only, never an address.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser
from django.db import close_old_connections, connections

from pap.common.constants import (
    CLEANER_EVERY_SECONDS,
    CLEANER_FIRST_RETRY_SECONDS,
    CLEANER_RETRY_SECONDS,
)
from pap.common.health import note_cleaner_run
from pap.common.probe import stamp_age_seconds
from pap.reader.service import clean_up, has_login

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Delete old codes, ended reader sessions and accounts not used for a year."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--daily", action="store_true", help="Keep running, once a day.")

    def handle(self, *args: Any, **options: Any) -> None:
        if not options["daily"]:
            done = clean_up()
            self.stdout.write(", ".join(f"{name}: {count}" for name, count in done.items()))
            return
        while True:
            time.sleep(run_once())


def run_once() -> int:
    """One daily run; returns the seconds to wait until the next one."""
    close_old_connections()
    try:
        if settings.READER_ENABLED or has_login():
            logger.info("readers cleaned", extra={"removed": clean_up()})
        else:
            logger.info("readers not cleaned: this server has no reader login")
        note_cleaner_run()
    except Exception:
        first = stamp_age_seconds(settings.CLEANER_STAMP_FILE) is None
        wait = CLEANER_FIRST_RETRY_SECONDS if first else CLEANER_RETRY_SECONDS
        logger.exception("readers could not be cleaned; trying again in %d seconds", wait)
        return wait
    finally:
        connections.close_all()
    return CLEANER_EVERY_SECONDS
