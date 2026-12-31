"""The live spreadsheet import (admins only).

    GET  /staff/v1/live-sheets                          the connected spreadsheets, and a run in
                                                        progress or waiting
    POST /staff/v1/live-sheets/{code}/load              Load Data: fetch, check, compare (202)
    GET  /staff/v1/live-imports                         every confirmed import (the audit log)
    GET  /staff/v1/live-imports/{id}                    a run: state, status bar, summary
    GET  /staff/v1/live-imports/{id}/records            its records, by view, tab and text
    GET  /staff/v1/live-imports/{id}/report             the result as a CSV file
    POST /staff/v1/live-imports/{id}/approve            first confirmation -> confirm_token
    POST /staff/v1/live-imports/{id}/import             second confirmation: save (202)

Loading and the preview never save anything. Only the last address does, and only with the
token of the first confirmation, given to the same admin for that exact preview.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any
from uuid import UUID

from django.core import signing
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from pap.staff import permissions as allowed
from pap.staff.actor import actor
from pap.staff.live import jobs, runs, sheets
from pap.staff.records import _alias, _StaffView
from pap.staff.uploads import UploadRateThrottle
from pap.util.response import ApiError, bad_request, not_found, unavailable

APPROVE_SALT = "pap.staff.live-import"
APPROVE_MAX_AGE = 60 * 60  # seconds between the two confirmations
VIEWS = ("new", "updated", "unchanged", "rejected", "duplicates", "missing", "missing_fields")
PAGE_SIZES = (25, 200)


def _folder() -> None:
    if runs.root() is None:
        raise unavailable("Live spreadsheet imports are not set up on this server.")
    try:
        sheets.connected()
    except ImproperlyConfigured as exc:
        raise unavailable(str(exc)) from exc


def _run(run_id: UUID) -> runs.Run:
    run = runs.find(run_id)
    if run is None:
        raise not_found("import")
    return run


def _saved(cursor: Any, run_id: UUID) -> dict[str, Any] | None:
    """A confirmed import from the audit log."""
    found = _history(cursor, "WHERE i.id = %s", (run_id,))
    return found[0] if found else None


def _history(cursor: Any, where: str = "", params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    cursor.execute(
        "SELECT i.id, i.created_at, u.id, u.display_name, i.sheet_code, i.sheet_name, "  # noqa: S608 - constant SQL
        "i.sheet_url, encode(i.file_sha256, 'hex'), i.fetched_at, i.approved_at, i.state_code, "
        "i.batch_id, i.outcome_code, i.summary, i.problem "
        f'FROM import_run i JOIN "user" u ON u.id = i.created_by {where}',
        params,
    )
    return [
        {
            "id": str(row[0]),
            "at": row[1].isoformat(),
            "by": {"id": str(row[2]), "name": row[3]},
            "sheet": {"code": row[4], "name": row[5], "url": row[6]},
            "sha256": row[7],
            "fetched_at": row[8].isoformat(),
            "approved_at": row[9].isoformat(),
            "state_code": row[10],
            "batch_id": str(row[11]) if row[11] else None,
            "outcome": row[12],
            "summary": json.loads(row[13]) if isinstance(row[13], str) else row[13],
            "problem": row[14],
        }
        for row in cursor.fetchall()
    ]


def _describe(run: runs.Run) -> dict[str, Any]:
    """What the console shows of a run. A job that stopped with the server is told as failed."""
    data = run.data
    state, problem, code = run.state, data.get("problem"), data.get("problem_code")
    if run.stopped():
        with connections[_alias()].cursor() as cursor:
            saved = _saved(cursor, run.id)
        state = runs.IMPORTED if saved and saved["outcome"] == "imported" else runs.FAILED
        if state == runs.FAILED:
            problem = "The server restarted while this was running. Nothing was saved. Load again."
            code = "interrupted"
    return {
        "id": str(run.id),
        "state": state,
        "sheet": data["sheet"],
        "started_by": data["started_by"],
        "started_at": data["started_at"],
        "fetched_at": data.get("fetched_at"),
        "finished_at": data.get("finished_at"),
        "progress": data.get("progress") if state in runs.WORKING else None,
        "problem": problem,
        "problem_code": code,
        "summary": data.get("summary"),
        "report": data.get("report"),
        "digest": data.get("digest"),
        "approval": data.get("approval"),
        "can_approve": state in (runs.READY, runs.APPROVED)
        and bool((data.get("summary") or {}).get("to_import")),
    }


class _LiveView(_StaffView):
    read_roles: tuple[str, ...] = allowed.ADMIN_ONLY
    write_roles: tuple[str, ...] = allowed.ADMIN_ONLY
    parser_classes = [JSONParser]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        _folder()


class LiveSheetsView(_LiveView):
    def get(self, request: Request) -> Response:
        current = next(
            (
                found
                for run in runs.recent()
                if (found := _describe(run))["state"]
                in (runs.LOADING, runs.READY, runs.APPROVED, runs.IMPORTING)
            ),
            None,
        )
        return Response({"sheets": [s.describe() for s in sheets.connected()], "current": current})


class LiveLoadView(_LiveView):
    throttle_classes = [UploadRateThrottle]

    def post(self, request: Request, code: str) -> Response:
        sheet = sheets.find(code)
        if sheet is None:
            raise ApiError(404, "not_found", f"No connected spreadsheet {code!r}.")
        for run in runs.recent():
            if run.state in runs.WORKING and not run.stopped():
                raise ApiError(
                    409,
                    "busy",
                    f"{run.data['started_by']['name']} started a load that is still running. "
                    "Wait until it finishes.",
                    {"id": str(run.id)},
                )
        runs.clean()
        person = actor(request)
        alias = _alias()
        folder = runs.root()
        if folder is None:
            raise unavailable("Live spreadsheet imports are not set up on this server.")
        run = runs.create(
            folder, sheet.describe(), {"id": str(person.id), "name": person.display_name}
        )
        jobs.start(run, lambda: jobs.load_and_check(run, sheet, person, alias))
        return Response(_describe(run.read()), status=202)


class LiveImportsView(_LiveView):
    def get(self, request: Request) -> Response:
        page, size = _paging(request)
        with connections[_alias()].cursor() as cursor:
            cursor.execute("SELECT count(*) FROM import_run")
            total = int(cursor.fetchone()[0])
            rows = _history(
                cursor,
                "ORDER BY i.created_at DESC, i.id LIMIT %s OFFSET %s",
                (size, (page - 1) * size),
            )
        return Response({"imports": rows, "total": total, "page": page, "page_size": size})


class LiveImportView(_LiveView):
    def get(self, request: Request, pk: UUID) -> Response:
        return Response(_describe(_run(pk)))


def _paging(request: Request) -> tuple[int, int]:
    try:
        page = int(request.query_params.get("page", 1))
        size = int(request.query_params.get("page_size", PAGE_SIZES[0]))
    except ValueError as exc:
        raise bad_request("`page` and `page_size` are whole numbers.") from exc
    if page < 1 or not 1 <= size <= PAGE_SIZES[1]:
        raise bad_request(f"`page` starts at 1 and `page_size` is 1 to {PAGE_SIZES[1]}.")
    return page, size


def _in_view(record: dict[str, Any], view: str | None) -> bool:
    if view is None:
        return True
    if view == "duplicates":
        return bool(record["duplicate"])
    if view == "missing_fields":
        return bool(record["missing_field"])
    return bool(record["outcome"] == view)


class LiveRecordsView(_LiveView):
    def get(self, request: Request, pk: UUID) -> Response:
        run = _run(pk)
        page, size = _paging(request)
        view = request.query_params.get("view") or None
        tab = request.query_params.get("tab") or None
        query = str(request.query_params.get("q", "")).strip().lower()
        if view is not None and view not in VIEWS:
            raise bad_request(f"`view` is one of: {', '.join(VIEWS)}.")
        plan = run.plan()
        found: list[dict[str, Any]]
        if view == "missing":
            found = [
                m
                for m in plan["missing"]
                if query in f"{m['label']} {m['id']} {m['kind_label']}".lower()
            ]
        else:
            found = [
                x
                for x in plan["records"]
                if _in_view(x, view)
                and tab in (None, x["tab"])
                and query in f"{x['label']} {x['row_key']} {x['tab']}".lower()
            ]
        start = (page - 1) * size
        return Response(
            {
                "view": view,
                "records": found[start : start + size],
                "total": len(found),
                "page": page,
                "page_size": size,
            }
        )


class LiveApproveView(_LiveView):
    def post(self, request: Request, pk: UUID) -> Response:
        run = _run(pk)
        shown = _describe(run)
        if shown["state"] not in (runs.READY, runs.APPROVED):
            raise ApiError(409, "not_ready", "This preview cannot be approved. Load again.")
        if not shown["can_approve"]:
            raise ApiError(409, "nothing_to_import", "Nothing in this spreadsheet is new.")
        if request.data.get("digest") != shown["digest"]:
            raise bad_request("Send the `digest` of the preview you reviewed.")
        person = actor(request)
        approval = {
            "by": {"id": str(person.id), "name": person.display_name},
            "at": timezone.now().isoformat(),
        }
        run.save(state=runs.APPROVED, approval=approval)
        token = signing.dumps(
            {"run": str(run.id), "digest": shown["digest"], "by": str(person.id)},
            salt=APPROVE_SALT,
        )
        summary = shown["summary"]
        return Response(
            {
                **_describe(run),
                "confirm_token": token,
                "final": {
                    "to_insert": summary["new"],
                    "to_update": summary["updated"],
                    "total_affected": summary["to_import"],
                    "left_out": summary["rejected"],
                    "tabs": [
                        {k: t[k] for k in ("tab", "new", "updated", "rejected")}
                        for t in shown["report"]["tabs"]
                        if t["new"] or t["updated"] or t["rejected"]
                    ],
                },
            }
        )


class LiveConfirmView(_LiveView):
    throttle_classes = [UploadRateThrottle]

    def post(self, request: Request, pk: UUID) -> Response:
        run = _run(pk)
        person = actor(request)
        try:
            agreed = signing.loads(
                str(request.data.get("confirm_token", "")),
                salt=APPROVE_SALT,
                max_age=APPROVE_MAX_AGE,
            )
        except signing.BadSignature:  # also covers an expired token
            agreed = None
        if agreed != {
            "run": str(run.id),
            "digest": run.data.get("digest"),
            "by": str(person.id),
        }:
            raise ApiError(
                400,
                "confirmation_required",
                "Review and approve this preview first, then confirm within one hour.",
            )
        if run.state != runs.APPROVED or not run.claim_import():
            raise ApiError(409, "already_started", "This import was already started.")
        run.save(state=runs.IMPORTING, problem=None)
        alias = _alias()
        jobs.start(run, lambda: jobs.save_approved(run, person, alias))
        return Response(_describe(run.read()), status=202)


class LiveReportView(_LiveView):
    """The success and failure report: every record saved, and every one left out with why."""

    def get(self, request: Request, pk: UUID) -> HttpResponse:
        with connections[_alias()].cursor() as cursor:
            saved = _saved(cursor, pk)
            if saved is None:
                raise not_found("finished import")
            cursor.execute("SELECT records FROM import_run WHERE id = %s", (pk,))
            raw = cursor.fetchone()[0]
        records = json.loads(raw) if isinstance(raw, str) else raw
        out = io.StringIO()
        out.write("\ufeff")
        write = csv.writer(out).writerow
        for line in (
            ("Import", saved["id"]),
            ("Result", saved["outcome"]),
            ("Problem", saved["problem"] or ""),
            ("Imported by", saved["by"]["name"]),
            ("When", saved["at"]),
            ("Spreadsheet", saved["sheet"]["name"], saved["sheet"]["url"]),
            ("Data fetched", saved["fetched_at"]),
            ("Added", saved["summary"]["new"]),
            ("Updated", saved["summary"]["updated"]),
            ("Left out", saved["summary"]["rejected"]),
        ):
            write([_cell(x) for x in line])
        write([])
        write(["Tab", "Row", "Row key", "Record", "Result", "Field", "Before", "After", "Why"])
        words = {"new": "Added", "updated": "Updated", "rejected": "Left out"}
        for x in records:
            head = [x["tab"], x["row"], x["row_key"], x["label"], words[x["outcome"]]]
            if x["outcome"] == "rejected":
                why = " ".join(p["problem"] for p in x["problems"])
                write([_cell(v) for v in (*head, "", "", "", why)])
                continue
            for c in x["changes"] or [{"label": "", "before": None, "after": None}]:
                before = c.get("before_label") or c["before"]
                after = c.get("after_label") or c["after"]
                write([_cell(v) for v in (*head, c["label"], before, after, c.get("note"))])
        response = HttpResponse(out.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="pap-import-{pk}.csv"'
        return response


def _cell(value: Any) -> Any:
    """A cell that a spreadsheet program shows as text and never runs as a formula."""
    if value is None:
        return ""
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{value}"
    return value


__all__ = [
    "LiveApproveView",
    "LiveConfirmView",
    "LiveImportView",
    "LiveImportsView",
    "LiveLoadView",
    "LiveRecordsView",
    "LiveReportView",
    "LiveSheetsView",
]
