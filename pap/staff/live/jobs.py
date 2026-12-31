"""The two jobs of a live import, each run in the background of a web worker.

1. load_and_check: download the sheet, check it and run the whole load in a transaction that is
   always undone. What it would change becomes the preview. Nothing is saved.
2. save_approved: after both confirmations, run the same load again on the same data. If it
   would no longer change exactly what the admin approved (someone edited a record meanwhile),
   it is undone and the admin looks again. If it does, the data and the record of who imported
   it (import_run) are kept in one transaction: both or neither.

Celery is not used because its containers have no database access here (compose.dev-server.yaml).
A job lost to a restart leaves nothing behind: its transaction is undone, and `Run.stopped`
tells the admin.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from pap.accounts.principal import StaffPrincipal
from pap.ingest.collection.importer import CollectionImporter
from pap.ingest.collection.upload import Hooks, OutOfScope, Upload, upload
from pap.staff.explain import explain
from pap.staff.live import plan as plans
from pap.staff.live import runs, sheets
from pap.staff.live.runs import Run

log = logging.getLogger(__name__)

LOCK_KEY = 728_301  # one live load at a time: two would wait on each other's rows

# stage -> (what the status bar says, from %, to %).
STAGES: dict[str, dict[str, tuple[str, int, int]]] = {
    runs.LOADING: {
        "fetching": ("Fetching the latest data from the spreadsheet", 0, 8),
        "reading": ("Reading and checking every tab", 8, 18),
        "preparing": ("Reading the current database records", 18, 22),
        "comparing": ("Comparing with the database", 22, 58),
        "summarising": ("Working out what would change", 58, 66),
        "repeating": ("Checking that a repeat import adds nothing", 66, 97),
        "finishing": ("Preparing the preview", 97, 100),
    },
    runs.IMPORTING: {
        "reading": ("Checking the approved data again", 0, 12),
        "preparing": ("Reading the current database records", 12, 16),
        "comparing": ("Writing the records", 16, 56),
        "summarising": ("Checking that the changes are the ones you approved", 56, 64),
        "repeating": ("Checking that nothing is saved twice", 64, 96),
        "finishing": ("Saving", 96, 100),
    },
}


class Refused(Exception):
    """The job ends here and nothing is saved; the message is for the admin."""

    def __init__(self, message: str, code: str = "failed") -> None:
        super().__init__(message)
        self.code = code


class Progress:
    """Writes the status bar's numbers to the run, at most a few times a second."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self.stage = ""
        self.at = 0.0

    def __call__(self, stage: str, done: int = 0, total: int = 0, tab: str | None = None) -> None:
        now = time.monotonic()
        if stage == self.stage and now - self.at < 0.4:
            return
        self.stage, self.at = stage, now
        label, low, high = STAGES[self.run.state][stage]
        share = min(done / total, 1) if total else 0
        self.run.save(
            progress={
                "stage": stage,
                "label": label,
                "percent": round(low + (high - low) * share),
                "done": done if total else None,
                "total": total or None,
                "tab": tab,
            }
        )


def start(run: Run, job: Callable[[], None]) -> None:
    """Run the job in the background (inside the request when threads are off, for tests)."""
    run.touch()
    if not settings.LIVE_IMPORT_THREADS:
        job()
        return

    def work() -> None:
        try:
            job()
        finally:
            connections.close_all()

    threading.Thread(target=work, name=f"live-import-{run.id}", daemon=True).start()


def _alive(run: Run, over: threading.Event) -> None:
    while not over.wait(5):
        run.touch()


def _guarded(run: Run, work: Callable[[], None]) -> str | None:
    """Do the work; on a failure write why to the run, and return it."""
    over = threading.Event()
    if settings.LIVE_IMPORT_THREADS:
        threading.Thread(target=_alive, args=(run, over), daemon=True).start()
    try:
        work()
        return None
    except (Refused, sheets.SheetError) as exc:
        problem, code = str(exc), getattr(exc, "code", "failed")
    except OutOfScope as exc:
        problem, code = f"Your role does not cover state {exc.state!r}.", "out_of_scope"
    except Exception:
        log.exception("live import failed", extra={"run": str(run.id)})
        problem = "Something went wrong on our side. Nothing was saved. Load the data again."
        code = "server_error"
    finally:
        over.set()
    run.save(state=runs.FAILED, problem=problem, problem_code=code, progress=None)
    return problem


def _one_at_a_time(cursor: Any) -> None:
    cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", (LOCK_KEY,))
    if not cursor.fetchone()[0]:
        raise Refused(
            "Another spreadsheet load is running. Wait until it finishes, then load again.", "busy"
        )


# ---------------------------------------------------------------- 1. load and check


def load_and_check(run: Run, sheet: sheets.Sheet, person: StaffPrincipal, using: str) -> None:
    tell = Progress(run)
    seen: dict[str, Any] = {}

    def inspect(importer: CollectionImporter, result: Upload) -> None:
        seen.update(plans.build(importer, result))

    def work() -> None:
        tell("fetching")
        sheets.download(sheet, run.sheet, lambda done, total: tell("fetching", done, total))
        run.save(fetched_at=timezone.now().isoformat())
        result = upload(
            run.sheet,
            check=True,
            using=using,
            allow_state=lambda state: person.covers(state, ()),
            hooks=Hooks(progress=tell, start=_one_at_a_time, inspect=inspect),
        )
        report = explain(result, run.sheet)
        ready = not (result.rejected or result.failed)
        if not seen:  # refused before any row was read
            seen.update(
                report={
                    "template_version": report["template_version"],
                    "state": report["state"],
                    "sha256": report["sha256"],
                    "tabs": [],
                    "notices": report["issues"],
                    "existing_duplicates": [],
                },
                summary=None,
                records=[],
                missing=[],
                digest=None,
            )
        elif result.failed:
            blocking = [i for i in report["issues"] if i["severity"] == "blocking"]
            seen["report"]["notices"] = blocking + seen["report"]["notices"]
        run.save_plan({k: seen[k] for k in ("records", "missing")})
        run.save(
            state=runs.READY if ready else runs.REFUSED,
            problem=None if ready else report["headline"],
            report=seen["report"],
            summary=seen["summary"],
            digest=seen["digest"],
            progress=None,
        )

    _guarded(run, work)


# ---------------------------------------------------------------- 2. the confirmed import


def _record(cursor: Any, run: Run, person: StaffPrincipal, **values: Any) -> None:
    """The audit row of a confirmed import (alter 0028)."""
    data = run.data
    cursor.execute(
        "INSERT INTO import_run (id, created_by, sheet_code, sheet_name, sheet_url, file_sha256, "
        "fetched_at, approved_at, state_code, batch_id, outcome_code, summary, records, problem) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            run.id,
            person.id,
            data["sheet"]["code"],
            data["sheet"]["name"],
            data["sheet"]["url"],
            bytes.fromhex(data["report"]["sha256"]),
            datetime.fromisoformat(data["fetched_at"]),
            datetime.fromisoformat(data["approval"]["at"]),
            data["report"]["state"],
            values.get("batch_id"),
            values["outcome"],
            json.dumps(values["summary"]),
            json.dumps(values.get("records", []), ensure_ascii=False, default=str),
            values.get("problem"),
        ),
    )


def save_approved(run: Run, person: StaffPrincipal, using: str) -> None:
    tell = Progress(run)
    seen: dict[str, Any] = {}

    def inspect(importer: CollectionImporter, result: Upload) -> None:
        seen.update(plans.build(importer, result))
        if seen["digest"] != run.data["digest"]:
            raise Refused(
                "The database changed after you approved this preview, so the import would no "
                "longer do exactly what you approved. Nothing was saved. Load the data again.",
                "changed_meanwhile",
            )

    def keep(cursor: Any, result: Upload) -> None:
        _record(
            cursor,
            run,
            person,
            outcome="imported",
            batch_id=result.batch_id,
            summary=seen["summary"],
            # Every record added, changed or left out; an unchanged one says nothing new.
            # The cells of a row that was left out are not kept: only where it is and why.
            records=[
                {**x, "changes": [] if x["outcome"] == plans.REJECTED else x["changes"]}
                for x in seen["records"]
                if x["outcome"] != plans.UNCHANGED
            ],
        )

    def work() -> None:
        result = upload(
            run.sheet,
            using=using,
            allow_state=lambda state: person.covers(state, ()),
            hooks=Hooks(progress=tell, start=_one_at_a_time, inspect=inspect, keep=keep),
        )
        if not result.written:
            raise Refused(
                explain(result, run.sheet)["headline"] + " Nothing was saved.", "checks_failed"
            )
        run.save(
            state=runs.IMPORTED,
            finished_at=timezone.now().isoformat(),
            summary=seen["summary"],
            progress=None,
        )

    problem = _guarded(run, work)
    if problem is None:
        return
    try:  # the data was undone, so the failure is recorded on its own
        with transaction.atomic(using=using), connections[using].cursor() as cursor:
            _record(
                cursor, run, person, outcome="failed", summary=run.data["summary"], problem=problem
            )
    except Exception:
        log.exception("failed live import could not be recorded", extra={"run": str(run.id)})
