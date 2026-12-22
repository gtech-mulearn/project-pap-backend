"""Load research workbooks into the claims ledger and published projections.

    python manage.py load_workbook "MP and MLA.xlsx" "PAP Field Data Collection.xlsx"
    python manage.py load_workbook --check <file>   # report problems, write nothing

Files load in the order given (the officials workbook first: it creates the seats that
local bodies are linked to). A file with any problem is rejected whole; nothing partial
is written. Re-running the same file adds nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction

from pap.ingest.constants import MAX_LISTED_PROBLEMS
from pap.ingest.importer import Importer
from pap.ingest.ledger import Ledger
from pap.ingest.photos import PhotoFile, read_photos
from pap.ingest.projector import close_rows, open_rows
from pap.ingest.workbooks import read_workbook


class Command(BaseCommand):
    help = "Check and load PAP research workbooks (.xlsx)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("files", nargs="+", type=Path)
        parser.add_argument("--check", action="store_true", help="check only; write nothing")
        parser.add_argument(
            "--only-mp-fund",
            action="store_true",
            help="load only the 'mp fund' sheet (MPLADS); the Lok Sabha seats must be loaded",
        )
        parser.add_argument(
            "--photos", type=Path, help="folder of portrait images named for the people they show"
        )
        parser.add_argument(
            "--media-dir",
            type=Path,
            help="folder the images are copied into (served as the public media site)",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        photo_files: dict[str, PhotoFile] = {}
        if options["photos"]:
            if not options["photos"].is_dir():
                raise CommandError(f"{options['photos']}: folder not found")
            photo_files, problems = read_photos(options["photos"])
            if problems:
                for line in problems:
                    self.stderr.write(f"  {line}")
                raise CommandError("photo folder rejected; nothing was written")
            if not options["check"] and not options["media_dir"]:
                raise CommandError("--photos needs --media-dir")
            self.stdout.write(f"{len(photo_files)} photo files read")
        batches = []
        for path in options["files"]:
            if not path.is_file():
                raise CommandError(f"{path}: file not found")
            batch = read_workbook(path, only_mp_fund=options["only_mp_fund"])
            if batch.errors:
                for line in batch.errors[:MAX_LISTED_PROBLEMS]:
                    self.stderr.write(f"  {line}")
                more = len(batch.errors) - MAX_LISTED_PROBLEMS
                if more > 0:
                    self.stderr.write(f"  ... and {more} more")
                raise CommandError(
                    f"{path.name}: {len(batch.errors)} problem(s); the whole file is rejected "
                    "and nothing was written"
                )
            self.stdout.write(
                f"{path.name}: checked {len(batch.candidates)} candidates, "
                f"{len(batch.sitting)} sitting members, {len(batch.ward_members)} ward "
                f"members, {len(batch.mp_fund)} MP fund rows, {len(batch.sources)} sources"
            )
            batches.append(batch)
        if options["check"]:
            self.stdout.write("check only: nothing written")
            return

        for batch in batches:
            with transaction.atomic(), connection.cursor() as cursor:
                ledger = Ledger(cursor, connection.connection)
                open_rows(ledger)  # names from link-only sources can be matched while loading
                report = Importer(
                    ledger,
                    batch,
                    photos=photo_files,
                    media_dir=options["media_dir"],
                ).run()
                close_rows(ledger)
            self.stdout.write(self.style.SUCCESS(f"{batch.path.name}: loaded"))
            for key, value in sorted(report.stats.items()):
                self.stdout.write(f"  {key}: {value}")
            for note in report.notes:
                self.stdout.write(f"  note: {note}")
            if report.possible_same_person:
                self.stdout.write("  possibly the same person (not merged; for the merge queue):")
                for line in report.possible_same_person:
                    self.stdout.write(f"    {line}")
