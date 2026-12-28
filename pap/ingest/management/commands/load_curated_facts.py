"""Add the sourced facts kept in the repository that this database does not have yet.

    python manage.py load_curated_facts --check
    python manage.py load_curated_facts

See pap/ingest/curated.py. `load_collection` runs this after every upload; run it by hand on a
database that was built another way. Running it again adds nothing.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DEFAULT_DB_ALIAS

from pap.ingest import curated


class Command(BaseCommand):
    help = "Add the missing sourced facts kept in pap/ingest/reference (state, districts, heads)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--state", default="kl")
        parser.add_argument("--check", action="store_true", help="report only; write nothing")
        parser.add_argument("--database", default=DEFAULT_DB_ALIAS)

    def handle(self, *args: Any, **options: Any) -> None:
        if curated.facts(options["state"]) is None:
            raise CommandError(f"no curated facts are kept for state {options['state']!r}")
        result = curated.apply(options["database"], options["state"], check=options["check"])
        for line in result.added:
            self.stdout.write(f"  added {line}")
        self.stdout.write(
            f"{len(result.added)} added, {result.already} already there, "
            f"{result.not_loaded} for local bodies not in this database"
        )
        for line in result.problems:
            self.stdout.write(self.style.WARNING(f"  not added: {line}"))
        for what, count, wanted in curated.district_counts(options["database"], options["state"]):
            style = self.style.SUCCESS if count >= wanted else self.style.WARNING
            self.stdout.write(style(f"  {what}: {count} of {wanted}"))
        if options["check"]:
            self.stdout.write(self.style.WARNING("check only: nothing was written"))
        if result.problems:
            raise CommandError(f"{len(result.problems)} fact(s) could not be added (see above)")
