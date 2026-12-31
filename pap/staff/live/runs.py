"""One run of a live import, kept as files on the server's disk.

    <LIVE_IMPORT_DIR>/<run id>/run.json      its state, progress, report and approval
                               sheet.xlsx    the data as it was fetched
                               plan.json     every record of the preview
                               alive         touched every few seconds while a job works
                               import.lock   made once, when the import starts

The preview must not touch the database, so nothing of it is stored there. Every web worker
sees the same folder. A finished import is in the import_run table (alter 0028); these files
are deleted a week later.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from django.conf import settings
from django.utils import timezone

KEEP_SECONDS = 7 * 24 * 3600
ALIVE_SECONDS = 60  # a job that has not shown life for this long has stopped

LOADING, READY, REFUSED = "loading", "ready", "refused"
APPROVED, IMPORTING, IMPORTED, FAILED = "approved", "importing", "imported", "failed"
WORKING = (LOADING, IMPORTING)


def root() -> Path | None:
    """The folder of all runs, or None when it is not set up."""
    return Path(settings.LIVE_IMPORT_DIR) if settings.LIVE_IMPORT_DIR else None


class Run:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.id = UUID(folder.name)
        self.sheet = folder / "sheet.xlsx"
        self.data: dict[str, Any] = {}

    def read(self) -> Run:
        self.data = json.loads((self.folder / "run.json").read_text(encoding="utf-8"))
        return self

    def _write(self, name: str, value: Any) -> None:
        # Written beside the file, then renamed: a reader never sees half of it.
        temp = self.folder / f".{name}-{uuid4().hex}"
        temp.write_text(json.dumps(value, ensure_ascii=False, default=str), encoding="utf-8")
        for attempt in range(20):
            try:
                temp.replace(self.folder / name)
                return
            except PermissionError:  # Windows, while another process reads it
                if attempt == 19:
                    raise
                time.sleep(0.02)

    def save(self, **changes: Any) -> None:
        self.data.update(changes)
        self._write("run.json", self.data)

    @property
    def state(self) -> str:
        return str(self.data["state"])

    # ------------------------------------------------------------ the preview

    def save_plan(self, plan: dict[str, Any]) -> None:
        self._write("plan.json", plan)

    def plan(self) -> dict[str, Any]:
        path = self.folder / "plan.json"
        if not path.is_file():
            return {"records": [], "missing": []}
        found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return found

    # ------------------------------------------------------------ signs of life

    def touch(self) -> None:
        (self.folder / "alive").touch()

    def stopped(self) -> bool:
        """A job was working on this run and has shown no life since (the server restarted)."""
        if self.state not in WORKING:
            return False
        try:
            seen = (self.folder / "alive").stat().st_mtime
        except FileNotFoundError:
            seen = (self.folder / "run.json").stat().st_mtime
        return time.time() - seen > ALIVE_SECONDS

    def claim_import(self) -> bool:
        """True for the one caller that may start this run's import, however often it is sent."""
        try:
            os.close(os.open(self.folder / "import.lock", os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            return False
        return True


def create(folder: Path, sheet: dict[str, str], person: dict[str, str]) -> Run:
    run_folder = folder / str(uuid4())
    run_folder.mkdir(parents=True, mode=0o700)
    run = Run(run_folder)
    run.touch()
    run.save(
        id=str(run.id),
        state=LOADING,
        sheet=sheet,
        started_by=person,
        started_at=timezone.now().isoformat(),
        progress=None,
        problem=None,
    )
    return run


def find(run_id: UUID) -> Run | None:
    folder = root()
    if folder is None or not (folder / str(run_id) / "run.json").is_file():
        return None
    return Run(folder / str(run_id)).read()


def recent() -> list[Run]:
    """Every run still on disk, newest first."""
    folder = root()
    if folder is None or not folder.is_dir():
        return []
    runs = [Run(p.parent).read() for p in folder.glob("*/run.json")]
    return sorted(runs, key=lambda r: str(r.data["started_at"]), reverse=True)


def clean() -> None:
    """Delete the files of runs older than a week that no job works on."""
    for run in recent():
        age = time.time() - (run.folder / "run.json").stat().st_mtime
        if age > KEEP_SECONDS and (run.state not in WORKING or run.stopped()):
            shutil.rmtree(run.folder, ignore_errors=True)
