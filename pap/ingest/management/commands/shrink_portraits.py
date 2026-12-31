"""`python manage.py shrink_portraits`: make the missing small copies of the people's portraits.

New portraits get theirs when they are uploaded or loaded; this is for the ones stored before
(31 Dec 2026). It writes only the small copies: no original and no record is changed.
`--check` only counts. Safe to run again at any time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.db.models import PersonCurrent
from pap.util import portraits


class Command(BaseCommand):
    help = "Make the missing small copies of large portraits."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--check", action="store_true", help="Count only; write nothing.")

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.MEDIA_DIR:
            raise CommandError("PAP_MEDIA_DIR is not set")
        folder = Path(settings.MEDIA_DIR)
        files = PersonCurrent.objects.exclude(photo_file=None).order_by("photo_file")
        made = fine = 0
        problems: list[str] = []
        for file in files.values_list("photo_file", flat=True).distinct():
            if not file:
                continue
            small = folder / portraits.small_name(file)
            try:
                copy = (
                    None if small.is_file() else portraits.small_copy((folder / file).read_bytes())
                )
                if copy is None:
                    fine += 1
                    continue
                if not options["check"]:
                    portraits.write_small(folder, file, copy)
                made += 1
            except (OSError, portraits.UnreadableImage) as error:
                problems.append(f"{file}: {error}")
        done = "to make" if options["check"] else "made"
        self.stdout.write(f"small copies {done}: {made}, nothing to do: {fine}")
        for problem in problems:
            self.stdout.write(f"  problem: {problem}")
