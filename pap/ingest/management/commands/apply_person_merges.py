"""Make the reviewed person merges kept in the repository that this database does not have yet.

    python manage.py apply_person_merges --check
    python manage.py apply_person_merges

See pap/ingest/person_merges.py. Run it once on a database that was built again from the
collection sheet. Running it again changes nothing.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DEFAULT_DB_ALIAS

from pap.ingest import person_merges


class Command(BaseCommand):
    help = "Merge the people recorded twice, as decided in pap/ingest/reference."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--state", default="kl")
        parser.add_argument("--check", action="store_true", help="report only; write nothing")
        parser.add_argument("--database", default=DEFAULT_DB_ALIAS)

    def handle(self, *args: Any, **options: Any) -> None:
        if person_merges.decisions(options["state"]) is None:
            raise CommandError(f"no person merges are kept for state {options['state']!r}")
        result = person_merges.apply(options["database"], options["state"], check=options["check"])
        for line in result.merged:
            self.stdout.write(f"  merged {line}")
        for line in result.kept_apart:
            self.stdout.write(f"  different people: {line}")
        for line in result.not_loaded:
            self.stdout.write(self.style.WARNING(f"  not in this database: {line}"))
        for line in result.problems:
            self.stdout.write(self.style.WARNING(f"  not done: {line}"))
        self.stdout.write(
            f"{len(result.merged)} merged, {len(result.kept_apart)} kept apart, "
            f"{result.already} already decided"
        )
        if options["check"]:
            self.stdout.write(self.style.WARNING("check only: nothing was written"))
        if result.problems:
            raise CommandError(f"{len(result.problems)} decision(s) could not be made (see above)")
