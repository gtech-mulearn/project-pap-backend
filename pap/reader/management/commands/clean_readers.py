"""`python manage.py clean_readers`: delete old codes, ended sessions and unused accounts.

Run it once a day in the web container (the hosted Celery has no database access). Safe to
run again at any time.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from pap.reader.service import clean_up


class Command(BaseCommand):
    help = "Delete old codes, ended reader sessions and accounts not used for a year."

    def handle(self, *args: Any, **options: Any) -> None:
        done = clean_up()
        self.stdout.write(", ".join(f"{name}: {count}" for name, count in done.items()))
