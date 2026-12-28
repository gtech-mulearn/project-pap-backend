"""One upload of a filled v2 collection template: the shared core of the `load_collection`
command and the staff upload endpoint.

Every upload checks before and after (pap/ingest/collection/checks.py):
- before: the file is read and checked, the database counted and scanned for duplicates;
- after: what was added is counted, the duplicate scan runs again, the hash chain of every
  touched record is recomputed, and the file is written a second time in a savepoint that
  is rolled back: that pass must add nothing. If the upload made a new duplicate, broke a
  chain or would add more on a second pass, the whole upload is undone.

`check=True` runs the whole load and then rolls it back, so it shows exactly what would
change. A bug in the loader raises and undoes everything (nothing partial is kept).
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.db import DEFAULT_DB_ALIAS, connections, transaction

from pap.ingest import curated
from pap.ingest.collection import checks
from pap.ingest.collection.importer import CollectionImporter
from pap.ingest.collection.reader import Collection, read_collection
from pap.ingest.ledger import Ledger
from pap.ingest.photos import PhotoFile
from pap.ingest.projector import close_rows, open_rows


class OutOfScope(Exception):
    """The file is for a state the uploading person may not load (nothing was written)."""

    def __init__(self, state: str) -> None:
        super().__init__(state)
        self.state = state


class _Rollback(Exception):
    """Raised to undo a transaction on purpose."""


@dataclass
class Upload:
    """What one upload did. `written` is true only when the load was kept."""

    found: Collection
    rejected: bool = False
    failed: bool = False
    checked_only: bool = False
    loaded: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    added: dict[str, int] = field(default_factory=dict)
    existing_duplicates: list[str] = field(default_factory=list)
    new_duplicates: list[str] = field(default_factory=list)
    chain_problems: list[str] = field(default_factory=list)
    second_pass_added: dict[str, int] = field(default_factory=dict)

    @property
    def written(self) -> bool:
        return not (self.rejected or self.failed or self.checked_only)

    def report(self) -> dict[str, Any]:
        """The full report (as the command's --report file and the endpoint's answer)."""
        return {
            "file": self.found.path.name,
            "sha256": self.found.sha256,
            "template_version": self.found.version,
            "state": self.found.state_code,
            "outcome": self.outcome,
            "loaded": self.loaded,
            "skipped": self.skipped,
            "added": self.added,
            "existing_duplicates": self.existing_duplicates,
            "new_duplicates": self.new_duplicates,
            "chain_problems": self.chain_problems,
            "second_pass_added": self.second_pass_added,
            "issues": [vars(i) for i in self.found.issues],
        }

    @property
    def outcome(self) -> str:
        if self.rejected:
            return "rejected"
        if self.failed:
            return "checks_failed"
        return "checked_only" if self.checked_only else "loaded"


def upload(
    path: Path,
    *,
    check: bool = False,
    photo_files: dict[str, PhotoFile] | None = None,
    media_dir: Path | None = None,
    using: str = DEFAULT_DB_ALIAS,
    allow_state: Callable[[str], bool] | None = None,
) -> Upload:
    """Check and load one file through the database connection `using`.

    `allow_state` (the website upload) says whether the uploading person may load the file's
    state; when it says no, OutOfScope is raised before anything is written."""
    photo_files = photo_files or {}
    found = read_collection(path)
    result = Upload(found)
    if found.rejected:
        result.rejected = True
        return result

    state = found.state_code or ""
    if allow_state is not None and not allow_state(state):
        raise OutOfScope(state)
    connection = connections[using]
    try:
        with transaction.atomic(using=using), connection.cursor() as cursor:
            ledger = Ledger(cursor, connection.connection)
            open_rows(ledger)  # names from link-only sources can be matched while loading
            # ---------------------------------------------- before: the database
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
            # The sheet links a seat or local body only to a district that is already there.
            for line in curated.apply(using, state, only_districts=True).problems:
                found.add("warn", None, None, f"district not added: {line}")
            pristine = copy.deepcopy(found)
            loaded = CollectionImporter(
                ledger, found, photo_files=photo_files, media_dir=media_dir
            ).run()

            # ---------------------------------------------- after
            after = checks.snapshot(cursor, state)
            result.loaded = loaded.loaded
            result.skipped = loaded.skipped
            result.added = checks.added(before, after)
            result.existing_duplicates = sorted(before.duplicates)
            result.new_duplicates = sorted(after.duplicates - before.duplicates)
            result.chain_problems = checks.verify_touched(cursor, loaded.touched)
            result.second_pass_added = _second_pass(pristine, photo_files, media_dir, state, using)
            result.failed = bool(
                result.new_duplicates or result.chain_problems or result.second_pass_added
            )
            result.checked_only = check
            if result.failed or check:
                raise _Rollback
            close_rows(ledger)
    except _Rollback:
        pass
    return result


def _second_pass(
    pristine: Collection,
    photo_files: dict[str, PhotoFile],
    media_dir: Path | None,
    state: str,
    using: str,
) -> dict[str, int]:
    """Write the same file again in a savepoint and roll it back: it must add nothing.

    Measured by counting records and rows in every table the loader writes, so a writer
    that inserts without the ledger's counters is caught too."""
    added: dict[str, int] = {}
    connection = connections[using]
    try:
        with transaction.atomic(using=using), connection.cursor() as cursor:
            ledger = Ledger(cursor, connection.connection)
            ledger.full_rows = True  # as the first pass left them (upload)
            before = checks.counts(cursor, state)
            CollectionImporter(
                ledger, pristine, photo_files=photo_files, media_dir=media_dir, audit=False
            ).run()
            added = checks.grown(before, checks.counts(cursor, state))
            raise _Rollback
    except _Rollback:
        pass
    return added
