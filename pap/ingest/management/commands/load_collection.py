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
"""

from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction

from pap.ingest.collection import checks
from pap.ingest.collection.importer import CollectionImporter
from pap.ingest.collection.reader import Collection, read_collection
from pap.ingest.ledger import Ledger
from pap.ingest.photos import PhotoFile, read_photos


class Rollback(Exception):
    """Raised to undo a transaction on purpose."""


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

        # ---------------------------------------------------- before: the file
        found = read_collection(path)
        self.stdout.write(
            f"{path.name}: template {found.version or '?'}, state {found.state_name or '?'} "
            f"({found.state_code or '?'}), local language {found.language or '?'}"
        )
        if found.rejected:
            self._issues(found, options["all"])
            raise CommandError("the file is rejected; nothing was written")

        report: dict[str, Any] = {}
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                ledger = Ledger(cursor, connection.connection)
                # ---------------------------------------------- before: the database
                state = found.state_code or ""
                before = checks.snapshot(cursor, state)
                cursor.execute(
                    "SELECT created_at FROM import_batch WHERE batch_key = %s",
                    (f"pap.collection:{found.sha256}",),
                )
                earlier = cursor.fetchone()
                if earlier:
                    found.add(
                        "info",
                        None,
                        None,
                        f"this exact file was loaded on {earlier[0]:%d-%m-%Y %H:%M}; "
                        "loading it again must add nothing",
                    )
                pristine = copy.deepcopy(found)
                result = CollectionImporter(
                    ledger, found, photo_files=photo_files, media_dir=options["media_dir"]
                ).run()

                # ---------------------------------------------- after
                after = checks.snapshot(cursor, state)
                new_records = checks.added(before, after)
                new_duplicates = sorted(after.duplicates - before.duplicates)
                chain_problems = checks.verify_touched(cursor, result.touched)
                repeat = self._second_pass(pristine, photo_files, options["media_dir"], state)
                report = {
                    "file": path.name,
                    "sha256": found.sha256,
                    "state": state,
                    "loaded": result.loaded,
                    "skipped": result.skipped,
                    "added": new_records,
                    "existing_duplicates": sorted(before.duplicates),
                    "new_duplicates": new_duplicates,
                    "chain_problems": chain_problems,
                    "second_pass_added": repeat,
                }
                self._summary(found, result.loaded, new_records)
                self._after(before, new_duplicates, chain_problems, repeat)
                self._issues(found, options["all"])
                failed = new_duplicates or chain_problems or repeat
                if failed:
                    raise CommandError(
                        "the after-upload checks failed (see above); the whole upload is undone"
                    )
                if options["check"]:
                    raise Rollback
        except Rollback:
            self.stdout.write(self.style.WARNING("check only: everything was rolled back"))
        finally:
            if options["report"] and report:
                report["issues"] = [vars(i) for i in found.issues]
                options["report"].write_text(
                    json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
                )
        if not options["check"]:
            self.stdout.write(self.style.SUCCESS(f"{path.name}: loaded"))

    def _second_pass(
        self,
        pristine: Collection,
        photo_files: dict[str, Any],
        media_dir: Path | None,
        state: str,
    ) -> dict[str, int]:
        """Write the same file again in a savepoint and roll it back: it must add nothing.

        Measured by counting records and rows in every table the loader writes, so a writer
        that inserts without the ledger's counters is caught too."""
        added: dict[str, int] = {}
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                ledger = Ledger(cursor, connection.connection)
                before = checks.counts(cursor, state)
                CollectionImporter(
                    ledger, pristine, photo_files=photo_files, media_dir=media_dir, audit=False
                ).run()
                added = checks.grown(before, checks.counts(cursor, state))
                raise Rollback
        except Rollback:
            pass
        return added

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

    def _after(
        self,
        before: checks.Snapshot,
        new_duplicates: list[str],
        chain_problems: list[str],
        repeat: dict[str, int],
    ) -> None:
        self.stdout.write("")
        self.stdout.write("Checks after the upload:")
        mark = {True: self.style.SUCCESS("ok  "), False: self.style.ERROR("FAIL")}
        self.stdout.write(f"  {mark[not new_duplicates]} no new duplicate records")
        for line in new_duplicates:
            self.stdout.write(f"       {line}")
        self.stdout.write(f"  {mark[not chain_problems]} ledger chain of every touched record")
        for line in chain_problems[:20]:
            self.stdout.write(f"       {line}")
        detail = ", ".join(f"{k}: {v}" for k, v in repeat.items())
        self.stdout.write(
            f"  {mark[not repeat]} uploading the same file again adds nothing"
            + (f" (it would add {detail})" if repeat else "")
        )
        if before.duplicates:
            self.stdout.write(
                f"  note {len(before.duplicates)} possible duplicate(s) were already in the "
                "database before this upload (see --report)"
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
