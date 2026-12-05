"""Fill person_current.search_key for people loaded before alter 0015.

    python manage.py backfill_search_keys

The key is derived from the English name claim (pap/util/names.py), so this writes nothing
a reader could not recompute. Re-running the workbook load does the same; use this when you
do not want to reload. Run it as the login that owns the tables (the public read login
cannot write). Safe to run again: only rows with no key are touched.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from pap.db.models import PersonCurrent
from pap.util import names


class Command(BaseCommand):
    help = "Fill person_current.search_key where it is empty."

    def handle(self, *args: Any, **options: Any) -> None:
        filled = 0
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('pap.user_id', id::text, true) FROM \"user\" "
                    "WHERE service_key = 'importer'"
                )
                if cursor.fetchone() is None:
                    raise CommandError("service account 'importer' missing: run bootstrap.sql")
            for person in PersonCurrent.objects.filter(search_key__isnull=True):
                key = names.search_key((person.name or {}).get("en"))
                if key:
                    PersonCurrent.objects.filter(pk=person.pk).update(search_key=key)
                    filled += 1
        self.stdout.write(f"search_key filled for {filled} people")
