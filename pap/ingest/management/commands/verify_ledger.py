"""Recompute every claim hash and check the chain links.

    python manage.py verify_ledger

Exit code 1 and a list of problems when a claim's stored hash is not the hash of its fields,
or its prev_hash is not the previous claim's hash. Needs a database login that can read the
hash columns (the owner or the importer, not the public read login). Run it before each
monthly release, since the release publishes the chain head.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from pap.ingest.constants import MAX_LISTED_PROBLEMS
from pap.ingest.ledger import verify_chain


class Command(BaseCommand):
    help = "Verify the claims ledger hash chain."

    def handle(self, *args: Any, **options: Any) -> None:
        with connection.cursor() as cursor:
            problems = verify_chain(cursor)
            cursor.execute("SELECT count(*) FROM claim")
            total = cursor.fetchone()
        if problems:
            for line in problems[:MAX_LISTED_PROBLEMS]:
                self.stderr.write(f"  {line}")
            if len(problems) > MAX_LISTED_PROBLEMS:
                self.stderr.write(f"  ... and {len(problems) - MAX_LISTED_PROBLEMS} more")
            raise CommandError(f"{len(problems)} problem(s) in the ledger")
        self.stdout.write(f"ledger ok: {total[0] if total else 0} claims checked")
