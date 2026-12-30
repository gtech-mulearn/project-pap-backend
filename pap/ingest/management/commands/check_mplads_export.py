"""Check that works reports downloaded from the MPLADS portal are complete, before using them.

    python manage.py check_mplads_export "Works Recommended.xlsx" "Works Sanctioned.xlsx"

See pap/ingest/mplads_export.py. It reads files only and never touches the database.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.ingest import mplads_export


class Command(BaseCommand):
    help = "Compare each MPLADS works report with its own Grand Total."
    requires_system_checks: list[str] = []

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("files", nargs="+", type=Path)

    def handle(self, *args: Any, **options: Any) -> None:
        bad = 0
        for path in options["files"]:
            try:
                found = mplads_export.check(path)
            except (mplads_export.NotAReport, OSError) as error:
                bad += 1
                self.stdout.write(self.style.ERROR(f"  not checked  {path.name}: {error}"))
                continue
            line = (
                f"{path.name}: {found.rows} works, amounts add up to {found.added}, "
                f"Grand Total {found.stated}"
            )
            if found.complete:
                self.stdout.write(f"  complete     {line}")
            else:
                bad += 1
                self.stdout.write(self.style.ERROR(f"  NOT COMPLETE {line}"))
        if bad:
            raise CommandError(
                f"{bad} file(s) must not be used: download them again, one MP a time"
            )
