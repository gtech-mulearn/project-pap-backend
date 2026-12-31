"""The staff edit API (/staff/v1/). Not part of the public read-only API.

    GET    kinds                               every editable kind and its fields (form schema)
    GET    kinds/{kind}/records?q=             find records of a kind by the value shown
    GET    records/{id}                        every field: value shown, claim, verified, history
    PATCH  records/{id}                        correct some fields
    PUT    records/{id}                        set every editable field (none may be missing)
    DELETE records/{id}                        withdraw (soft delete), with a reason
    POST   kinds/{kind}/records                add a record (with a source; people are checked
                                               against others of the same name)
    POST   records/{id}/restore                undo a withdrawal
    DELETE records/{id}/fields/{field}         clear one value

{id} is the record's public ID (URL-encoded: it holds "/" and "#") or its entity UUID.

A write's JSON body: `reason` (required), `values` (PATCH, PUT), and optionally `source`
(an existing source `{"id": ...}` or a web link `{"url", "title", "publisher", ...}`; without
one an editorial fix cites the source of the value it corrects), `valid_from`, `expected`
(field -> the claim ID the editor saw; 409 if it changed meanwhile), `machine_translated`
(fields whose text is machine translated) and, for DELETE, `cascade`.

Add ?check=1 to any write to see the before/after it would make without saving anything.

Answers: 200 with what changed; 400 a value or request refused (with every problem); 401 not
signed in; 403 a role or state the person does not hold (or a password change or 2FA setup
still owed); 404 no such record; 409 changed meanwhile, still named by other records, or
withdrawn; 422 a field that cannot be edited or a broken rule; 429 too many writes; 503 edits
are off here.

Every address needs a signed-in staff member (Authorization: Bearer <access token>, see
pap/accounts/). Reads are open to every staff role; writes need the role in
pap/staff/permissions.py and a grant covering the record's state. Every write is recorded as
the signed-in person. STAFF_EDITS_ENABLED still switches the whole API off (503).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import unquote
from uuid import UUID

from django.conf import settings
from django.db import DatabaseError, IntegrityError, connections, transaction
from django.http import FileResponse, HttpResponse
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.accounts.authentication import StaffJWTAuthentication
from pap.accounts.permissions import StaffOnly, roles_for
from pap.api.reports.throttles import ReportRateThrottle
from pap.staff import context, feedback, maps, previews
from pap.staff import permissions as allowed
from pap.staff import registry as r
from pap.staff import warnings as warn
from pap.staff.actor import actor
from pap.staff.edits import EditError, Editor, Record
from pap.util.constants import NO_STORE
from pap.util.response import ApiError, unavailable

log = logging.getLogger(__name__)

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


class EditRateThrottle(ReportRateThrottle):
    """One bucket per connection; only writes count."""

    scope = "staff_edits"

    def allow_request(self, request: Any, view: Any) -> bool:
        if request.method not in WRITE_METHODS:
            return True
        return bool(super(ReportRateThrottle, self).allow_request(request, view))


def _alias() -> str:
    if not settings.STAFF_EDITS_ENABLED:
        raise unavailable("Editing is switched off on this server.")
    alias = settings.STAFF_EDIT_DATABASE
    if alias not in settings.DATABASES:
        raise unavailable("Editing is not set up on this server.")
    return str(alias)


def _checking(request: Request) -> bool:
    return str(request.query_params.get("check", "")).lower() in {"1", "true", "yes"}


class _StaffView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffOnly]
    throttle_classes = [EditRateThrottle]
    read_roles: tuple[str, ...] = allowed.READ
    write_roles: tuple[str, ...] = allowed.EDIT

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        _alias()  # switched off answers 503 before sign-in is even checked
        super().initial(request, *args, **kwargs)

    def run(self, request: Request, work: Callable[[Editor], Any], *, write: bool) -> Any:
        """Run `work` in one transaction on the write alias; roll back reads and checks."""
        alias = _alias()
        check = write and _checking(request)
        connection = connections[alias]
        try:
            with transaction.atomic(using=alias):
                with connection.cursor() as cursor:
                    editor = Editor(
                        cursor,
                        connection.connection,
                        actor(request),
                        roles_for(self, request.method) if write else (),
                    )
                    result = work(editor)
                if check or not write:
                    transaction.set_rollback(True, using=alias)
        except EditError as exc:
            raise ApiError(exc.status, exc.code, exc.message, exc.details) from exc
        except IntegrityError as exc:  # two edits of one field crossed
            log.warning("staff edit conflict", extra={"error": str(exc)[:200]})
            raise ApiError(
                409, "changed_meanwhile", "Another edit was saved at the same time; try again."
            ) from exc
        except DatabaseError as exc:
            log.exception("staff edit failed")
            raise ApiError(
                500, "server_error", "The edit could not be saved; nothing was changed."
            ) from exc
        if write:
            log.info(
                "staff edit",
                extra={"method": request.method, "path": request.path, "check": check},
            )
        if isinstance(result, dict) and write:
            result = {**result, "check": check, "saved": not check}
        return result

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = NO_STORE
        origin = request.headers.get("Origin")
        allowed = settings.STAFF_ALLOWED_ORIGINS
        if origin and origin in allowed:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response["Access-Control-Max-Age"] = "600"
            response["Vary"] = "Origin"
        return response

    def options(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """CORS preflight: no body."""
        return Response(status=204)


def _ref(raw: str) -> str:
    """The record ID from the URL (a client may encode it once or twice)."""
    return unquote(raw)


class KindsView(_StaffView):
    def get(self, request: Request) -> Response:
        _alias()
        return Response({"kinds": [k.describe() for k in r.KINDS.values()]})


class KindRecordsView(_StaffView):
    def get(self, request: Request, kind: str) -> Response:
        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")
        query = str(request.query_params.get("q", "")).strip()

        def work(e: Editor) -> Any:
            from pap.staff.extras import DEFAULT_SORT, EXTRAS
            from pap.staff.lists import Lists

            table = Lists(e).table(
                found,
                request.query_params,
                extras=EXTRAS.get(found.code),
                default_sort=DEFAULT_SORT.get(found.code, "label"),
            )
            # `records` keeps the earlier search answer (id, title, withdrawn) for callers
            # written against it; `rows` is the table (A19).
            table["records"] = (
                e.search(found, query)
                if query
                else [
                    {"id": row["id"], "title": row["label"], "withdrawn": row["withdrawn"]}
                    for row in table["rows"]
                ]
            )
            return table

        return Response(self.run(request, work, write=False))

    def post(self, request: Request, kind: str) -> Response:
        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")

        def work(e: Editor) -> Any:
            body, codes = warn.accepted(request.data)
            found_warnings = warn.for_create(e, found, body)
            return _created(e, request, found, body, codes, found_warnings)

        result = self.run(request, work, write=True)
        return Response(result, status=200 if result.get("check") else 201)


def _created(
    e: Editor,
    request: Request,
    kind: r.Kind,
    body: Any,
    codes: set[str],
    found_warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """An add, answered the same way on every route: errors first, then the warnings must be
    accepted, then the preview's labels and effects and the follow-on suggestions (A12, A13,
    A33)."""
    result = e.create(kind, body)  # errors answer before warnings
    warn.require(found_warnings, codes, _checking(request))  # undoes the save if refused
    result = previews.for_create(e, kind, result)
    follow = context.suggestions(e, kind, result["id"], created=True)
    return {**result, "warnings": found_warnings, "next": follow}


class ContextAddView(_StaffView):
    """POST: add a record on its parent's page (N50, A33); the parent comes from the address
    and a different one in the body is refused. `?via=` names the field when a kind can hang on
    the parent in more than one way."""

    def post(self, request: Request, ref: str, kind: str) -> Response:
        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")

        def work(e: Editor) -> Any:
            parent = e.find(_ref(ref))
            body, codes = warn.accepted(request.data)
            body = context.with_parent(parent, found, body, request.query_params.get("via"))
            found_warnings = warn.for_create(e, found, body)
            return _created(e, request, found, body, codes, found_warnings)

        result = self.run(request, work, write=True)
        return Response(result, status=200 if result.get("check") else 201)


class ContestsAllSeatsView(_StaffView):
    """POST: one contest for every seat of a general election, in one step; ?check=1."""

    def post(self, request: Request, ref: str) -> Response:
        return Response(
            self.run(
                request,
                lambda e: context.contests_for_all_seats(e, _ref(ref), request.data),
                write=True,
            )
        )


class WardsRangeView(_StaffView):
    """POST: wards `from` to `to` of a local body in one delimitation; ?check=1."""

    def post(self, request: Request, ref: str) -> Response:
        return Response(
            self.run(request, lambda e: context.wards_range(e, _ref(ref), request.data), write=True)
        )


class NamedTableView(_StaffView):
    """GET: one kind's table under a readable path (/posts, /elections, ...): the same
    answer as GET /kinds/{kind}/records. Records are added through that route."""

    kind = ""

    def get(self, request: Request) -> Response:
        return KindRecordsView.get(self, request, self.kind)  # type: ignore[arg-type]


class ExportView(_StaffView):
    """GET: a section's table as a CSV file (N43, A29), with the table's filters."""

    def get(self, request: Request, kind: str) -> HttpResponse:
        from pap.staff.csvio import export

        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")
        name, text = self.run(
            request, lambda e: export(e, found, request.query_params), write=False
        )
        response = HttpResponse(text, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class ImportTemplateView(_StaffView):
    """GET: a blank import file of a kind, with its rules and an example; ?as=csv or xlsx."""

    def get(self, request: Request, kind: str) -> HttpResponse:
        from pap.staff import templates

        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")
        wanted = str(request.query_params.get("as", "xlsx")).lower()
        if wanted not in templates.TYPES:
            raise ApiError(400, "bad_request", "`as` is xlsx or csv.")
        response = HttpResponse(
            templates.build(found, wanted), content_type=templates.TYPES[wanted]
        )
        name = f"pap-{found.code}-template.{wanted}"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class ImportView(_StaffView):
    """POST: add or change a section's records from a CSV or .xlsx file in the columns of the
    export or of the import template (N43, A29); ?check=1 previews.
    Rows that would need an extractor's upload go through the editor's rules like any edit."""

    parser_classes = (MultiPartParser, FormParser)

    def post(self, request: Request, kind: str) -> Response:
        from pap.staff.csvio import import_csv

        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")
        upload = request.FILES.get("file")
        if upload is None:
            raise ApiError(400, "bad_request", "Send the file in the `file` form field.")
        data = upload.read()
        return Response(
            self.run(request, lambda e: import_csv(e, found, data, request.data), write=True)
        )


class OptionsView(_StaffView):
    """GET: drop-down choices of a kind, with readable labels (A10)."""

    def get(self, request: Request, kind: str) -> Response:
        from pap.staff.lists import Lists

        found = r.kind_of(kind)
        if found is None:
            raise ApiError(404, "not_found", f"No editable kind {kind!r}.")
        return Response(
            self.run(request, lambda e: Lists(e).options(found, request.query_params), write=False)
        )


class ListsView(_StaffView):
    """GET: every pick list with its labels, and which list each field uses (A10)."""

    def get(self, request: Request) -> Response:
        from pap.staff import labels

        _alias()
        fields = {
            kind.code: {f.key: labels.list_name_of(f) for f in kind.fields if f.type == r.CODE}
            for kind in r.KINDS.values()
        }
        from pap.staff.edits import COLLECTION_METHODS

        lists = {
            **labels.all_lists(),
            # How the research team collected a value (the Data collector source, D34).
            "collection_method": [{"code": c, "label": t} for c, t in COLLECTION_METHODS.items()],
        }
        return Response({"lists": lists, "fields": fields})


class SectionsView(_StaffView):
    """GET: a record with the records that hang on it, section by section (A33)."""

    def get(self, request: Request, ref: str) -> Response:
        from pap.staff.lists import record_sections

        return Response(
            self.run(
                request,
                lambda e: record_sections(e, _ref(ref), request.query_params),
                write=False,
            )
        )


class HistoryView(_StaffView):
    """GET: the change history of a record and the records attached to it (A37)."""

    def get(self, request: Request, ref: str) -> Response:
        from pap.staff.history import history

        return Response(
            self.run(request, lambda e: history(e, _ref(ref), request.query_params), write=False)
        )


class ActivityView(_StaffView):
    """GET: the activity log, everything done on the platform and by whom (admins only)."""

    read_roles = allowed.ADMIN_ONLY

    def get(self, request: Request) -> Response:
        from pap.staff.activity import activity

        return Response(self.run(request, lambda e: activity(e, request.query_params), write=False))


class CitedByView(_StaffView):
    """GET: every record and field that cites a source (N45, A30)."""

    def get(self, request: Request, ref: str) -> Response:
        from pap.staff.cited import cited_by

        return Response(
            self.run(request, lambda e: cited_by(e, _ref(ref), request.query_params), write=False)
        )


class OverviewView(_StaffView):
    """GET: the dashboard's statistics, ready for charts (N48, A31)."""

    def get(self, request: Request) -> Response:
        from pap.staff.overview import overview

        return Response(self.run(request, lambda e: overview(e, request.query_params), write=False))


class SearchView(_StaffView):
    """GET: the console's global search across every kind (N40, A35)."""

    def get(self, request: Request) -> Response:
        from pap.staff.search import search

        return Response(self.run(request, lambda e: search(e, request.query_params), write=False))


class PeopleView(_StaffView):
    """GET: every person with completeness and verification (A1, A4, A8, A9)."""

    def get(self, request: Request) -> Response:
        from pap.staff.people import people

        return Response(self.run(request, lambda e: people(e, request.query_params), write=False))


class PersonView(_StaffView):
    """GET: one person with every stored detail and section (A1, A5, A7, A9, A17)."""

    def get(self, request: Request, ref: str) -> Response:
        from pap.staff.people import person

        return Response(
            self.run(request, lambda e: person(e, _ref(ref), request.query_params), write=False)
        )


def _admin_only_boundary(e: Editor, record: Record) -> None:
    """Withdrawing or restoring a shape changes the public map, which an admin decides."""
    if record.kind.code == "boundary" and e.principal is not None and not e.principal.is_admin:
        raise EditError(
            403,
            "role_required",
            "Only an admin may take a shape off the map or bring one back.",
            {"roles": ["admin"]},
        )


class RecordView(_StaffView):
    def get(self, request: Request, ref: str) -> Response:
        def work(e: Editor) -> Any:
            return e.describe(e.find(_ref(ref)))

        return Response(self.run(request, work, write=False))

    def _edit(self, request: Request, ref: str, full: bool) -> Response:
        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            e.lock(record)
            body, codes = warn.accepted(request.data)
            found_warnings = warn.for_patch(e, record, body)
            result = e.patch(record, body, full=full)  # errors answer before warnings
            warn.require(found_warnings, codes, _checking(request))  # undoes the save if refused
            result = previews.for_patch(e, record, result)
            follow = context.suggestions(e, record.kind, record.public_id, created=False)
            return {**result, "warnings": found_warnings, "next": follow}

        return Response(self.run(request, work, write=True))

    def patch(self, request: Request, ref: str) -> Response:
        return self._edit(request, ref, full=False)

    def put(self, request: Request, ref: str) -> Response:
        return self._edit(request, ref, full=True)

    def delete(self, request: Request, ref: str) -> Response:
        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            _admin_only_boundary(e, record)
            e.lock(record)
            body, codes = warn.accepted(request.data)
            found_warnings = warn.for_withdraw(e, record)
            result = e.withdraw(record, body)  # errors answer before warnings
            warn.require(found_warnings, codes, _checking(request))  # undoes the save if refused
            return {**previews.for_withdraw(e, record, result), "warnings": found_warnings}

        return Response(self.run(request, work, write=True))


class RestoreView(_StaffView):
    def post(self, request: Request, ref: str) -> Response:
        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            _admin_only_boundary(e, record)
            e.lock(record)
            return previews.for_restore(e, record, e.restore(record, request.data))

        return Response(self.run(request, work, write=True))


class ObservationSourcesView(_StaffView):
    """A field observation's documents: GET lists them, POST adds one."""

    def get(self, request: Request, ref: str) -> Response:
        return Response(
            self.run(request, lambda e: e.observation_sources(e.find(_ref(ref))), write=False)
        )

    def post(self, request: Request, ref: str) -> Response:
        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            e.lock(record)
            return e.add_observation_source(record, request.data)

        result = self.run(request, work, write=True)
        return Response(result, status=200 if result.get("check") else 201)


class FieldView(_StaffView):
    def delete(self, request: Request, ref: str, field_key: str) -> Response:
        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            e.lock(record)
            return e.clear(record, field_key, request.data)

        return Response(self.run(request, work, write=True))


class ExternalIdsView(_StaffView):
    """A record's official IDs (external_id): GET lists live and retired, POST adds one."""

    def get(self, request: Request, ref: str) -> Response:
        from pap.staff import crosswalk

        def work(e: Editor) -> Any:
            return crosswalk.listing(e, e.find(_ref(ref)))

        return Response(self.run(request, work, write=False))

    def post(self, request: Request, ref: str) -> Response:
        from pap.staff import crosswalk

        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            e.lock(record)
            return crosswalk.add(e, record, request.data)

        result = self.run(request, work, write=True)
        return Response(result, status=200 if result.get("check") else 201)


class ExternalIdRetireView(_StaffView):
    def post(self, request: Request, pk: UUID) -> Response:
        from pap.staff import crosswalk

        return Response(
            self.run(request, lambda e: crosswalk.retire(e, pk, request.data), write=True)
        )


# ---------------------------------------------------------------- reference rows


class TopicsView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import reference

        return Response(self.run(request, reference.topics, write=False))

    def post(self, request: Request) -> Response:
        from pap.staff import reference

        result = self.run(request, lambda e: reference.add_topic(e, request.data), write=True)
        return Response(result, status=200 if result.get("check") else 201)


class TopicView(_StaffView):
    def patch(self, request: Request, code: str) -> Response:
        from pap.staff import reference

        return Response(
            self.run(request, lambda e: reference.edit_topic(e, code, request.data), write=True)
        )


class TopicLabelsView(_StaffView):
    def post(self, request: Request, code: str) -> Response:
        from pap.staff import reference

        result = self.run(
            request, lambda e: reference.add_topic_label(e, code, request.data), write=True
        )
        return Response(result, status=200 if result.get("check") else 201)


class TopicLabelView(_StaffView):
    def delete(self, request: Request, code: str, ref: str) -> Response:
        from pap.staff import reference

        state = request.query_params.get("state")
        return Response(
            self.run(
                request,
                lambda e: reference.remove_topic_label(e, code, _ref(ref), state, request.data),
                write=True,
            )
        )


class LocalBodyTypesView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import reference

        return Response(self.run(request, reference.local_body_types, write=False))


class LocalBodyTypeView(_StaffView):
    def patch(self, request: Request, code: str) -> Response:
        from pap.staff import reference

        return Response(
            self.run(
                request, lambda e: reference.edit_local_body_type(e, code, request.data), write=True
            )
        )


class CoverageView(_StaffView):
    """GET ?place=: one place's coverage, dataset by dataset, in readable words (A32).
    PUT: set a state for one or many places, a period and optionally the places inside;
    ?check=1 previews."""

    def get(self, request: Request) -> Response:
        from pap.staff import coverage

        place = str(request.query_params.get("place", "")).strip()
        if not place:
            raise ApiError(400, "bad_request", "Name the place in `place`.")
        return Response(
            self.run(request, lambda e: coverage.place(e, place, request.query_params), write=False)
        )

    def put(self, request: Request) -> Response:
        from pap.staff import coverage, reference

        def work(editor: Any) -> Any:
            allowed = {
                "place_id",
                "places",
                "include_inside",
                "dataset_code",
                "state",
                "period",
                "rti_request_id",
                "checked_on",
                "source_id",
                "source",
            }
            reason = reference._reason(request.data, allowed)
            return coverage.set_coverage(editor, request.data, reason)

        return Response(self.run(request, work, write=True))


class CoverageGridView(_StaffView):
    """GET: the coverage register's grid, places by datasets, with filters (A32)."""

    def get(self, request: Request) -> Response:
        from pap.staff import coverage

        return Response(
            self.run(request, lambda e: coverage.grid(e, request.query_params), write=False)
        )


# ---------------------------------------------------------------- reports and RTI requests


class ReportsView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import triage

        state, kind, offset = (
            request.query_params.get(name) or None for name in ("state", "type", "offset")
        )
        return Response(
            self.run(request, lambda e: triage.reports(e, state, kind, offset), write=False)
        )


class ReportView(_StaffView):
    def get(self, request: Request, reference: str) -> Response:
        from pap.staff import triage

        return Response(self.run(request, lambda e: triage.report(e, reference), write=False))


class ReportActionView(_StaffView):
    """POST reports/{ref}/check | sources | close | reply."""

    def post(self, request: Request, reference: str, action: str) -> Response:
        from pap.staff import triage

        actions = {
            "check": triage.check_report,
            "sources": triage.add_report_source,
            "close": triage.close_report,
        }
        if action == "reply":
            result = self.run(
                request, lambda e: feedback.add_reply(e, reference, request.data), write=True
            )
            if not result["check"]:
                result |= _deliver(request, reference, UUID(result["reply_id"]))
            return Response(result, status=201 if result["added"] and not result["check"] else 200)
        work = actions.get(action)
        if work is None:
            raise ApiError(404, "not_found", f"No report action {action!r}.")
        result = self.run(request, lambda e: work(e, reference, request.data), write=True)
        return Response(result, status=201 if action == "sources" and not result["check"] else 200)


def _deliver(request: Request, reference: str, reply_id: UUID) -> dict[str, Any]:
    try:
        return feedback.deliver(_alias(), actor(request).id, reference, reply_id)
    except EditError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.details) from exc


class ReportReplySendView(_StaffView):
    """POST reports/{ref}/replies/{id}/send: try a failed email again."""

    def post(self, request: Request, reference: str, pk: UUID) -> Response:
        self.run(request, lambda e: feedback.check_scope(e, reference), write=True)
        return Response(_deliver(request, reference, pk))


class ReaderBlockView(_StaffView):
    """POST readers/{id}/block | unblock. Admins only."""

    write_roles = allowed.ADMIN_ONLY

    def post(self, request: Request, pk: UUID, action: str) -> Response:
        if action not in ("block", "unblock"):
            raise ApiError(404, "not_found", f"No reader action {action!r}.")
        blocked = action == "block"
        return Response(
            self.run(request, lambda e: feedback.set_blocked(e, pk, blocked), write=True)
        )


class FeaturesView(_StaffView):
    """The reader features: every staff role sees them, admins switch them."""

    write_roles = allowed.ADMIN_ONLY

    def get(self, request: Request) -> Response:
        return Response(self.run(request, feedback.features, write=False))

    def patch(self, request: Request) -> Response:
        return Response(
            self.run(request, lambda e: feedback.set_features(e, request.data), write=True)
        )


class MapSettingsView(_StaffView):
    """What the public map shows: every staff role sees it, admins change it."""

    write_roles = allowed.ADMIN_ONLY

    def get(self, request: Request) -> Response:
        state = request.query_params.get("state", "")
        return Response(self.run(request, lambda e: maps.settings(e, state), write=False))

    def patch(self, request: Request) -> Response:
        return Response(self.run(request, lambda e: maps.set_settings(e, request.data), write=True))


class MapUploadView(_StaffView):
    def get(self, request: Request, pk: UUID) -> Response:
        return Response(self.run(request, lambda e: maps.read_upload(e, pk), write=False))


class MapUploadShapesView(_StaffView):
    """GET: the preview, new shapes beside the ones shown now."""

    def get(self, request: Request, pk: UUID) -> Response:
        return Response(
            self.run(
                request, lambda e: maps.upload_shapes(e, pk, request.query_params), write=False
            )
        )


class MapUploadActionView(_StaffView):
    """POST map-uploads/{id}/publish | take-back. Admins only; ?check=1 previews."""

    write_roles = allowed.ADMIN_ONLY

    def post(self, request: Request, pk: UUID, action: str) -> Response:
        work = {"publish": maps.publish, "take-back": maps.take_back}.get(action)
        if work is None:
            raise ApiError(404, "not_found", f"No map upload action {action!r}.")
        check = _checking(request)
        return Response(self.run(request, lambda e: work(e, pk, request.data, check), write=True))


class RtiRequestsView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import triage

        place = request.query_params.get("place") or None
        return Response(self.run(request, lambda e: triage.rti_requests(e, place), write=False))

    def post(self, request: Request) -> Response:
        from pap.staff import triage

        result = self.run(request, lambda e: triage.add_rti_request(e, request.data), write=True)
        return Response(result, status=200 if result.get("check") else 201)


class RtiRequestView(_StaffView):
    def patch(self, request: Request, pk: UUID) -> Response:
        from pap.staff import triage

        return Response(
            self.run(
                request, lambda e: triage.edit_rti_request(e, str(pk), request.data), write=True
            )
        )


class RtiReplyView(_StaffView):
    def post(self, request: Request, pk: UUID) -> Response:
        from pap.staff import triage

        result = self.run(
            request, lambda e: triage.add_rti_reply(e, str(pk), request.data), write=True
        )
        return Response(result, status=200 if result.get("check") else 201)


class RtiCloseView(_StaffView):
    def post(self, request: Request, pk: UUID) -> Response:
        from pap.staff import triage

        return Response(
            self.run(
                request, lambda e: triage.close_rti_request(e, str(pk), request.data), write=True
            )
        )


# ---------------------------------------------------------------- person merges


class MergeQueueView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import merges

        return Response(self.run(request, merges.queue, write=False))


class MergeQueueResolveView(_StaffView):
    def post(self, request: Request, pk: UUID) -> Response:
        from pap.staff import merges

        return Response(
            self.run(request, lambda e: merges.resolve(e, str(pk), request.data), write=True)
        )


class MergesView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import merges

        person = request.query_params.get("person") or None
        return Response(self.run(request, lambda e: merges.merges(e, person), write=False))

    def post(self, request: Request) -> Response:
        from pap.staff import merges

        result = self.run(
            request,
            lambda e: previews.for_merge(e, merges.merge(e, request.data)),
            write=True,
        )
        return Response(result, status=200 if result.get("check") else 201)


class MergeReverseView(_StaffView):
    def post(self, request: Request, pk: UUID) -> Response:
        from pap.staff import merges

        return Response(
            self.run(
                request,
                lambda e: previews.for_merge(
                    e, merges.reverse(e, str(pk), request.data), reverse=True
                ),
                write=True,
            )
        )


# ---------------------------------------------------------------- files (pap/staff/files.py)


class _FileView(_StaffView):
    parser_classes = [MultiPartParser]
    limit = 0

    def sent(self, request: Request) -> tuple[Any, dict[str, Any]]:
        """The uploaded file (refused unread when too large) and the other form fields."""
        from pap.staff.files import Upload

        sent = request.FILES.get("file")
        upload = None
        if sent is not None:
            if sent.size > self.limit:
                raise ApiError(
                    413, "too_large", f"The file is larger than {self.limit // 1024 // 1024} MB."
                )
            upload = Upload(sent.name or "", sent.read())
        form = {key: request.data.get(key) for key in request.data if key != "file"}
        return upload, form

    def created(self, request: Request, work: Callable[[Editor, str], Any]) -> Response:
        alias = _alias()
        result = self.run(request, lambda e: work(e, alias), write=True)
        status = 200 if result.get("check") or result.get("created") is False else 201
        return Response(result, status=status)


class DocumentsView(_FileView):
    def post(self, request: Request) -> Response:
        from pap.staff import files

        self.limit = files.MAX_DOCUMENT_BYTES
        upload, form = self.sent(request)
        return self.created(request, lambda e, alias: files.add_document(e, alias, upload, form))


class DocumentFileView(_StaffView):
    """GET: the stored file of an uploaded source, for staff to open and check it."""

    def get(self, request: Request, ref: str) -> FileResponse:
        from pap.staff import files

        found = self.run(request, lambda e: files.document_file(e, _ref(ref)), write=False)
        response = FileResponse(
            found["path"].open("rb"),
            content_type=found["media_type"],
            as_attachment=not found["inline"],
            filename=found["filename"],
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox"
        return response


class ImagesView(_FileView):
    def post(self, request: Request, ref: str) -> Response:
        from pap.ingest.constants import MAX_PHOTO_BYTES
        from pap.staff import files

        self.limit = MAX_PHOTO_BYTES
        upload, form = self.sent(request)
        return self.created(
            request, lambda e, alias: files.add_image(e, alias, _ref(ref), upload, form)
        )


class MapUploadsView(_FileView):
    """GET: the uploads of map shapes. POST: check a file and keep it for an admin."""

    def get(self, request: Request) -> Response:
        return Response(
            self.run(request, lambda e: maps.uploads(e, request.query_params), write=False)
        )

    def post(self, request: Request) -> Response:
        from pap.staff import files

        self.limit = files.MAX_BOUNDARY_BYTES
        upload, form = self.sent(request)
        return self.created(request, lambda e, alias: maps.add_upload(e, alias, upload, form))


class BoundariesView(_FileView):
    def get(self, request: Request, ref: str) -> Response:
        from pap.staff import files

        return Response(self.run(request, lambda e: files.boundaries(e, _ref(ref)), write=False))

    def post(self, request: Request, ref: str) -> Response:
        from pap.staff import files

        self.limit = files.MAX_BOUNDARY_BYTES
        upload, form = self.sent(request)
        return self.created(
            request, lambda e, alias: files.add_boundary(e, alias, _ref(ref), upload, form)
        )


# ---------------------------------------------------------------- Verified (pap/staff/verify.py)


class VerifyView(_StaffView):
    write_roles = allowed.VERIFY

    def post(self, request: Request, ref: str) -> Response:
        from pap.staff import verify

        def work(e: Editor) -> Any:
            record = e.find(_ref(ref))
            e.lock(record)
            return previews.for_verify(verify.verify(e, record, request.data))

        return Response(self.run(request, work, write=True))


class BulkVerifyView(_StaffView):
    """POST: verify many records at once (N42, A28); ?check=1 previews."""

    write_roles = allowed.VERIFY

    def post(self, request: Request) -> Response:
        from pap.staff import verify

        return Response(
            self.run(
                request,
                lambda e: previews.for_verify(verify.bulk_verify(e, request.data)),
                write=True,
            )
        )


class UnverifiedView(_StaffView):
    def get(self, request: Request) -> Response:
        from pap.staff import verify

        params = request.query_params
        return Response(self.run(request, lambda e: verify.unverified(e, params), write=False))
