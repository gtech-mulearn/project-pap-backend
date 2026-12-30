"""Load a filled PAP data collection template (v2) into the ledger.

    python manage.py load_collection "PAP xl sheet template v2.xlsx"            # load
    python manage.py load_collection file.xlsx --check                          # rehearse
    python manage.py load_collection file.xlsx --photos "pap images" --media-dir media

Every run checks before and after the upload (pap/ingest/collection/checks.py):
- before: the file is read and checked, the database counted and scanned for duplicates;
- after: what was added is counted, the duplicate scan runs again, the hash chain of every
  touched record is recomputed, and the file is written a second time in a savepoint that
  is rolled back: that pass must add nothing. If the upload made a new duplicate, broke a
  chain or would add more on a second pass, the whole upload is undone.

Rows with problems are skipped or loaded with a warning, and every problem is listed;
--check runs the whole load and then rolls it back, so it shows exactly what would change.

A row ticked "Verified?" (template 2.1) loads verified in the name of the checker whose
email is in "Verified by": the account is found by the email's SHA-256 (user.email_sha256)
and must hold the checker role for the file's state. Any other ticked row loads unverified
with a warning. The email itself is never stored.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DEFAULT_DB_ALIAS

from pap.ingest import curated
from pap.ingest.collection.reader import Collection
from pap.ingest.collection.upload import Upload, upload
from pap.ingest.photos import PhotoFile, read_photos
from pap.ingest.ward_seats import wards_with_many_seats

WARDS_SHOWN = 10  # of the wards in too many seats; the count gives the rest


class Command(BaseCommand):
    help = "Check and load a filled PAP data collection template (.xlsx)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("file", type=Path)
        parser.add_argument("--check", action="store_true", help="rehearse; write nothing")
        parser.add_argument("--photos", type=Path, help="folder with the files named on Photos")
        parser.add_argument("--media-dir", type=Path, help="where photo files are stored")
        parser.add_argument("--report", type=Path, help="write the full report as JSON here")
        parser.add_argument("--all", action="store_true", help="list every problem")

    def handle(self, *args: Any, **options: Any) -> None:
        path: Path = options["file"]
        if not path.is_file():
            raise CommandError(f"{path}: file not found")
        photo_files: dict[str, PhotoFile] = {}
        if options["photos"]:
            photo_files, problems = read_photos(options["photos"])
            for line in problems:
                self.stderr.write(f"  photo folder: {line}")
            if not options["check"] and not options["media_dir"]:
                raise CommandError("--photos needs --media-dir")

        result = upload(
            path, check=options["check"], photo_files=photo_files, media_dir=options["media_dir"]
        )
        found = result.found
        self.stdout.write(
            f"{path.name}: template {found.version or '?'}, state {found.state_name or '?'} "
            f"({found.state_code or '?'}), local language {found.language or '?'}"
        )
        if options["report"] and not result.rejected:
            options["report"].write_text(
                json.dumps(result.report(), ensure_ascii=False, indent=1, default=str),
                encoding="utf-8",
            )
        if result.rejected:
            self._issues(found, options["all"])
            raise CommandError("the file is rejected; nothing was written")
        self._summary(found, result.loaded, result.added)
        self._after(result)
        self._issues(found, options["all"])
        if result.failed:
            raise CommandError(
                "the after-upload checks failed (see above); the whole upload is undone"
            )
        if result.checked_only:
            self.stdout.write(self.style.WARNING("check only: everything was rolled back"))
        else:
            self.stdout.write(self.style.SUCCESS(f"{path.name}: loaded"))
            self._curated(found.state_code)

    def _curated(self, state: str | None) -> None:
        """Add the sourced facts kept in the repository that this database lacks (the state's
        name, heads of local bodies), so building a database again does not lose them."""
        if not state:
            return
        result = curated.apply(DEFAULT_DB_ALIAS, state)
        if result.added:
            self.stdout.write(f"Added {len(result.added)} fact(s) kept in the repository")
        for line in result.problems:
            self.stdout.write(self.style.WARNING(f"  not added: {line}"))
        for what, count, wanted in curated.district_counts(DEFAULT_DB_ALIAS, state):
            style = self.style.SUCCESS if count >= wanted else self.style.WARNING
            self.stdout.write(style(f"  {what}: {count} of {wanted}"))
        many = wards_with_many_seats(state)
        style = self.style.WARNING if many else self.style.SUCCESS
        self.stdout.write(style(f"  wards in more than two Assembly seats: {len(many)}"))
        for ward, seats in many[:WARDS_SHOWN]:
            self.stdout.write(self.style.WARNING(f"    {ward}: {seats} seats"))
        if len(many) > WARDS_SHOWN:
            self.stdout.write(self.style.WARNING(f"    and {len(many) - WARDS_SHOWN} more"))

    # ---------------------------------------------------- output

    def _summary(self, found: Collection, loaded: dict[str, int], new: dict[str, int]) -> None:
        self.stdout.write("")
        self.stdout.write(f"{'Tab':<24}{'rows':>6}{'loaded':>8}{'skipped':>9}{'warnings':>10}")
        warnings = Counter(i.tab for i in found.issues if i.level == "warn")
        for tab in found.spec.tabs:
            rows = found.rows.get(tab, [])
            if not rows:
                continue
            skipped = sum(1 for r in rows if r.skipped)
            self.stdout.write(
                f"{tab:<24}{len(rows):>6}{loaded.get(tab, 0):>8}{skipped:>9}{warnings[tab]:>10}"
            )
        self.stdout.write("")
        if new:
            self.stdout.write("Added to the database:")
            for kind, count in new.items():
                self.stdout.write(f"  {kind}: {count}")
        else:
            self.stdout.write("Added to the database: nothing (everything was already there)")

    def _after(self, result: Upload) -> None:
        self.stdout.write("")
        self.stdout.write("Checks after the upload:")
        mark = {True: self.style.SUCCESS("ok  "), False: self.style.ERROR("FAIL")}
        self.stdout.write(f"  {mark[not result.new_duplicates]} no new duplicate records")
        for line in result.new_duplicates:
            self.stdout.write(f"       {line}")
        self.stdout.write(
            f"  {mark[not result.chain_problems]} ledger chain of every touched record"
        )
        for line in result.chain_problems[:20]:
            self.stdout.write(f"       {line}")
        repeat = result.second_pass_added
        detail = ", ".join(f"{k}: {v}" for k, v in repeat.items())
        self.stdout.write(
            f"  {mark[not repeat]} uploading the same file again adds nothing"
            + (f" (it would add {detail})" if repeat else "")
        )
        if result.existing_duplicates:
            self.stdout.write(
                f"  note {len(result.existing_duplicates)} possible duplicate(s) were already "
                "in the database before this upload (see --report)"
            )

    def _issues(self, found: Collection, show_all: bool) -> None:
        counts = Counter(i.level for i in found.issues)
        self.stdout.write("")
        self.stdout.write(
            "Problems: "
            + ", ".join(
                f"{counts.get(level, 0)} {level}" for level in ("reject", "skip", "warn", "info")
            )
        )
        limit = None if show_all else 60
        shown = 0
        for level in ("reject", "skip", "warn", "info"):
            for issue in (i for i in found.issues if i.level == level):
                if limit is not None and shown >= limit:
                    break
                self.stdout.write(f"  {issue}")
                shown += 1
        if limit is not None and len(found.issues) > limit:
            self.stdout.write(f"  ... and {len(found.issues) - limit} more (use --all or --report)")
