"""Work the staff do on private registers: readers' error reports and RTI requests.

Reports (the public intake writes them; nothing here is public):

    GET  /staff/v1/reports?state=received&type=comment&offset=0    newest first
    GET  /staff/v1/reports/{RPT-2032-0001}
    POST /staff/v1/reports/{ref}/check             received -> checked
    POST /staff/v1/reports/{ref}/sources           a document that came with the report
    POST /staff/v1/reports/{ref}/close             {resolution, note, claim_id | record_id}
    POST /staff/v1/reports/{ref}/reply             see feedback.py

A report is closed once, as `corrected` or `explained`, and closing writes the dated public
note on the record (correction_note, append-only). `corrected` names the claim that made the
correction: a staff edit (a claim that supersedes another) of the reported record, made after
the report came in. That claim gets a `report_correction` event naming the report, which is
never a verification. Nothing reopens a closed report; a new report starts again.

Two more ways to close leave nothing public: `answered` (a reply was written) and `rejected`
(spam, abuse or not for us). A private comment ends only in one of these.

RTI requests (the private register behind "Requested by RTI"):

    GET   /staff/v1/rti-requests?place={id}
    POST  /staff/v1/rti-requests                   {place_id, topic_code, office, text, ...}
    PATCH /staff/v1/rti-requests/{uuid}            filing date, reference, due and appeal dates
    POST  /staff/v1/rti-requests/{uuid}/replies    {source, received_on, outcome}
    POST  /staff/v1/rti-requests/{uuid}/close

The state follows what happened, as the collection loader keeps it: prepared until it is
filed, filed once it has a filing date, replied when a reply is in (closed when the reply
refuses), closed when the staff close it. Every write carries a `reason`.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import TYPE_CHECKING, Any

from pap.ingest.text import personal_data_error
from pap.shared.constants import LANGUAGES
from pap.staff import checks, feedback
from pap.staff import registry as r
from pap.staff.edits import DEFAULT_STATE, EditError, _today, bad, parse_request

if TYPE_CHECKING:
    from pap.staff.edits import Editor

REPORT_STATES = ("received", "checked", "closed")
REPORT_TYPES = ("correction", "missing_source", "record_submission", "right_of_reply", "comment")
PUBLIC_RESOLUTIONS = ("corrected", "explained")
PRIVATE_RESOLUTIONS = ("answered", "rejected")
RESOLUTIONS = PUBLIC_RESOLUTIONS + PRIVATE_RESOLUTIONS
CORRECTION_EVENT = "report_correction"
RTI_OUTCOMES = ("answered", "refused")
_REFERENCE = re.compile(r"RPT-[0-9]{4}-[0-9]{4,}")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
MAX_LISTED = 200


def _body(body: Any, allowed: set[str], *, source: bool = False) -> tuple[dict[str, Any], Any]:
    """The request's own keys, plus the reason (and the document, where one is taken)."""
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    meta = {"reason", "source"} if source else {"reason"}
    unknown = sorted(set(body) - allowed - meta)
    if unknown:
        raise bad(f"unknown keys: {', '.join(unknown)}", {"allowed": sorted(allowed | meta)})
    request = parse_request({k: v for k, v in body.items() if k in meta}, meta)
    return body, request


def _json(raw: Any) -> Any:
    return json.loads(raw) if isinstance(raw, str) else raw


def _text_map(given: Any, what: str, *, required: bool = True) -> dict[str, str] | None:
    """A text map checked language by language (script and personal data)."""
    if given is None and not required:
        return None
    if isinstance(given, str):
        given = {"en": given}
    if not isinstance(given, dict) or not any(given.values()):
        raise bad(f'`{what}` is the text by language, like {{"en": "..."}}')
    out, problems = {}, {}
    for lang, value in given.items():
        if value is None:
            continue
        if lang not in LANGUAGES:
            problems[lang] = f"the language is one of {', '.join(LANGUAGES)}"
            continue
        cleaned, problem = checks.check(r.Field(f"{what}.{lang}", r.TEXT, what), value)
        if problem:
            problems[lang] = problem
        else:
            out[lang] = cleaned
    if problems:
        raise bad(f"`{what}` has problems", {"fields": problems})
    return out


def _date(value: Any, what: str) -> date | None:
    if value is None:
        return None
    checked, problem = checks.check(r.Field(what, r.DATE, what), value)
    if problem:
        raise bad(f"`{what}` {problem}")
    found = date.fromisoformat(checked)
    if found > _today():
        raise bad(f"`{what}` is in the future")
    return found


# ---------------------------------------------------------------- reports

_REPORT_COLUMNS = (
    "r.id, r.public_reference, r.report_type_code, r.issue_kind_code, r.page_path, "
    "r.suggested_url, e.public_id, r.target_claim_id, r.description, r.workflow_state_code, "
    "r.resolution_code, r.created_at, r.closed_at"
)


def _report_row(editor: Editor, row: tuple[Any, ...]) -> dict[str, Any]:
    editor.ledger.cursor.execute(
        "SELECT c.public_id, c.hash12, c.title ->> 'en' FROM report_source s "
        "JOIN source_current c ON c.entity_id = s.source_record_id WHERE s.report_id = %s "
        "ORDER BY s.id",
        (row[0],),
    )
    sources = [
        {"id": pid, "source": hash12 or None, "title": title}
        for pid, hash12, title in editor.ledger.cursor.fetchall()
    ]
    return {
        "reference": row[1],
        "type": row[2],
        "issue": row[3],
        "page_path": row[4],
        "suggested_url": row[5],
        "record_id": row[6],
        "claim_id": str(row[7]) if row[7] else None,
        "description": _json(row[8]),
        "state": row[9],
        "resolution": row[10],
        "received_at": row[11].isoformat() if row[11] else None,
        "closed_at": row[12].isoformat() if row[12] else None,
        "sources": sources,
        "sender": feedback.sender(editor, row[0]),
        "replies": feedback.replies(editor, row[0]),
    }


def reports(
    editor: Editor, state: str | None, kind: str | None = None, offset: str | None = None
) -> dict[str, Any]:
    if state is not None and state not in REPORT_STATES:
        raise bad(f"`state` is one of: {', '.join(REPORT_STATES)}")
    if kind is not None and kind not in REPORT_TYPES:
        raise bad(f"`type` is one of: {', '.join(REPORT_TYPES)}")
    if offset is not None and not re.fullmatch(r"[0-9]{1,7}", offset):
        raise bad("`offset` is a whole number")
    total = editor.ledger.fetch_required(
        "SELECT count(*) FROM report r WHERE (%s::text IS NULL OR r.workflow_state_code = %s) "
        "AND (%s::text IS NULL OR r.report_type_code = %s)",
        (state, state, kind, kind),
    )[0]
    editor.ledger.cursor.execute(
        f"SELECT {_REPORT_COLUMNS} FROM report r "  # noqa: S608 - columns are a literal above
        "LEFT JOIN entity e ON e.id = r.target_entity_id "
        "WHERE (%s::text IS NULL OR r.workflow_state_code = %s) "
        "AND (%s::text IS NULL OR r.report_type_code = %s) "
        "ORDER BY r.created_at DESC, r.id DESC LIMIT %s OFFSET %s",
        (state, state, kind, kind, MAX_LISTED, int(offset or 0)),
    )
    rows = editor.ledger.cursor.fetchall()
    return {"reports": [_report_row(editor, row) for row in rows], "total": total}


def _report(editor: Editor, reference: str, *, lock: bool = False) -> tuple[Any, ...]:
    if not _REFERENCE.fullmatch(reference):
        raise EditError(404, "not_found", f"No report has the reference {reference!r}.")
    row = editor.ledger.fetchone(
        f"SELECT {_REPORT_COLUMNS}, r.target_entity_id FROM report r "  # noqa: S608 - literal
        "LEFT JOIN entity e ON e.id = r.target_entity_id WHERE r.public_reference = %s"
        + (" FOR UPDATE OF r" if lock else ""),
        (reference,),
    )
    if row is None:
        raise EditError(404, "not_found", f"No report has the reference {reference!r}.")
    return tuple(row)


def report(editor: Editor, reference: str) -> dict[str, Any]:
    return _report_row(editor, _report(editor, reference))


def check_report(editor: Editor, reference: str, body: Any) -> dict[str, Any]:
    """A reviewer has read the report and checked it against the record."""
    _body(body, set())
    row = _report(editor, reference, lock=True)
    editor.allow_record(row[13])
    if row[9] == "closed":
        raise EditError(409, "closed", "This report is closed.")
    if row[9] == "checked":
        return {"reference": reference, "state": "checked", "changed": False}
    editor.ledger.cursor.execute(
        "UPDATE report SET workflow_state_code = 'checked' WHERE id = %s", (row[0],)
    )
    return {"reference": reference, "state": "checked", "changed": True}


def add_report_source(editor: Editor, reference: str, body: Any) -> dict[str, Any]:
    """A document that came with the report (kept once, cited by its page)."""
    _, request = _body(body, set(), source=True)
    if not request.source:
        raise bad("name the document in `source`")
    row = _report(editor, reference, lock=True)
    if row[9] == "closed":
        raise EditError(409, "closed", "This report is closed.")
    home = (
        editor.ledger.fetch_required("SELECT state_code FROM entity WHERE id = %s", (row[13],))[0]
        if row[13]
        else DEFAULT_STATE
    )
    source = editor.source(home, request.source)
    if editor.ledger.fetchone(
        "SELECT 1 FROM report_source WHERE report_id = %s AND source_record_id = %s",
        (row[0], source.id),
    ):
        raise EditError(409, "exists", "The report already has this document.")
    page = (request.source or {}).get("page")
    editor.ledger.cursor.execute(
        "INSERT INTO report_source (report_id, source_record_id, source_locators) "
        "VALUES (%s, %s, %s)",
        (row[0], source.id, json.dumps([{"page": page}]) if isinstance(page, int) else None),
    )
    return {"reference": reference, "source": source.hash12 or None, "added": True}


def _close_privately(
    editor: Editor, row: tuple[Any, ...], given: dict[str, Any], resolution: str
) -> dict[str, Any]:
    """Close without anything public: no note and no claim event."""
    if extra := sorted(k for k in ("note", "claim_id", "record_id") if given.get(k)):
        raise bad(f"`{resolution}` leaves nothing public: leave out {', '.join(extra)}")
    if resolution == "answered" and not feedback.replies(editor, row[0]):
        raise EditError(409, "no_reply", "Write a reply before closing this as answered.")
    editor.ledger.cursor.execute(
        "UPDATE report SET workflow_state_code = 'closed', resolution_code = %s, "
        "closed_at = now() WHERE id = %s",
        (resolution, row[0]),
    )
    return {
        "reference": row[1],
        "state": "closed",
        "resolution": resolution,
        "record_id": row[6],
        "note": None,
    }


def close_report(editor: Editor, reference: str, body: Any) -> dict[str, Any]:
    """Close a report as corrected (naming the correcting claim) or explained, and put the
    dated note on the record's page."""
    given, request = _body(body, {"resolution", "note", "claim_id", "record_id"})
    row = _report(editor, reference, lock=True)
    editor.allow_record(row[13])
    if row[9] == "closed":
        raise EditError(409, "closed", "This report is closed already.")
    resolution = given.get("resolution")
    if resolution not in RESOLUTIONS:
        raise bad(f"`resolution` is one of: {', '.join(RESOLUTIONS)}")
    if resolution in PRIVATE_RESOLUTIONS:
        return _close_privately(editor, row, given, resolution)
    if row[2] == "comment":
        raise bad("a comment is private: close it as `answered` or `rejected`")
    note = _text_map(given.get("note"), "note")
    target = row[13]
    if given.get("record_id"):
        named = editor.find_any(str(given["record_id"]))
        if target is not None and named[0] != target:
            raise bad("the report names another record; leave out `record_id`")
        target = named[0]
    event: tuple[Any, str] | None = None
    if resolution == "corrected":
        claim_ref = str(given.get("claim_id") or "")
        if not _UUID.fullmatch(claim_ref):
            raise bad("a corrected report names the correcting claim in `claim_id`")
        claim = editor.ledger.fetchone(
            "SELECT id, state_code, entity_id, supersedes_claim_id, created_at FROM claim "
            "WHERE id = %s",
            (claim_ref,),
        )
        if claim is None:
            raise bad(f"no claim has the ID {claim_ref!r}")
        if target is not None and claim[2] != target:
            raise bad("the correcting claim is not on the reported record")
        if claim[3] is None:
            raise bad("the correcting claim must replace an earlier value (an edit)")
        if claim[4] < row[11]:
            raise bad("the correcting claim was made before the report came in")
        target = claim[2]
        event = (claim[0], claim[1])
    elif given.get("claim_id"):
        raise bad("only a corrected report names a claim")
    if target is None:
        raise bad("this report names no record: give the record the note goes on in `record_id`")
    editor.allow(
        editor.ledger.fetch_required("SELECT state_code FROM entity WHERE id = %s", (target,))[0]
    )
    event_id, event_state = None, None
    if event is not None:
        found = editor.ledger.fetch_required(
            "INSERT INTO claim_event (state_code, claim_id, event_type_code, report_id, reason, "
            "event_key) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (
                event[1],
                event[0],
                CORRECTION_EVENT,
                row[0],
                json.dumps(request.reason, ensure_ascii=False),
                f"{CORRECTION_EVENT}:{row[0]}:{event[0]}",
            ),
        )
        event_id, event_state = found[0], event[1]
    editor.ledger.cursor.execute(
        "INSERT INTO correction_note (entity_id, report_id, claim_event_state_code, "
        "claim_event_id, resolution_code, note_on, note_text, note_key) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            target,
            row[0],
            event_state,
            event_id,
            resolution,
            _today(),
            json.dumps(note, ensure_ascii=False),
            f"report:{row[0]}",
        ),
    )
    editor.ledger.cursor.execute(
        "UPDATE report SET workflow_state_code = 'closed', resolution_code = %s, "
        "closed_at = now() WHERE id = %s",
        (resolution, row[0]),
    )
    record = editor.ledger.fetch_required("SELECT public_id FROM entity WHERE id = %s", (target,))
    return {
        "reference": reference,
        "state": "closed",
        "resolution": resolution,
        "record_id": record[0],
        "note": note,
    }


# ---------------------------------------------------------------- RTI requests

_TOPICS = r.Field("topic_code", r.CODE, "Topic", list_name="rti_topic")
_DATASETS = r.Field("dataset_code", r.CODE, "Dataset", list_name="coverage_dataset")
_PLACES = ("state", "district", "constituency", "local_body", "ward")
_RTI_COLUMNS = (
    "q.id, e.public_id, q.topic_code, q.dataset_code, q.request_reference, q.request_text, "
    "q.receiving_office_name, q.filed_on, q.due_on, q.appeal_filed_on, q.workflow_state_code, "
    "q.closed_at"
)


def _rti_row(editor: Editor, row: tuple[Any, ...]) -> dict[str, Any]:
    editor.ledger.cursor.execute(
        "SELECT y.received_on, c.public_id, c.title ->> 'en' FROM rti_reply y "
        "JOIN source_current c ON c.entity_id = y.source_record_id "
        "WHERE y.rti_request_id = %s ORDER BY y.received_on, y.id",
        (row[0],),
    )
    replies = [
        {"received_on": on.isoformat(), "source_id": pid, "title": title}
        for on, pid, title in editor.ledger.cursor.fetchall()
    ]
    return {
        "id": str(row[0]),
        "place": row[1],
        "topic_code": row[2],
        "dataset_code": row[3],
        "request_reference": row[4],
        "text": _json(row[5]),
        "office": _json(row[6]),
        "filed_on": row[7].isoformat() if row[7] else None,
        "due_on": row[8].isoformat() if row[8] else None,
        "appeal_filed_on": row[9].isoformat() if row[9] else None,
        "state": row[10],
        "closed_at": row[11].isoformat() if row[11] else None,
        "replies": replies,
    }


def rti_requests(editor: Editor, place_ref: str | None) -> dict[str, Any]:
    place = editor.find_any(place_ref) if place_ref else None
    editor.ledger.cursor.execute(
        f"SELECT {_RTI_COLUMNS} FROM rti_request q "  # noqa: S608 - literal columns
        "JOIN entity e ON e.id = q.target_entity_id "
        "WHERE %s::uuid IS NULL OR q.target_entity_id = %s "
        "ORDER BY q.created_at DESC LIMIT %s",
        (place[0] if place else None, place[0] if place else None, MAX_LISTED),
    )
    return {"requests": [_rti_row(editor, row) for row in editor.ledger.cursor.fetchall()]}


def _rti(editor: Editor, pk: str) -> tuple[Any, ...]:
    """One request, locked. Every write reads it here first, so the scope is checked here."""
    if not _UUID.fullmatch(pk):
        raise EditError(404, "not_found", f"No RTI request has the ID {pk!r}.")
    row = editor.ledger.fetchone(
        f"SELECT {_RTI_COLUMNS} FROM rti_request q "  # noqa: S608 - literal columns
        "JOIN entity e ON e.id = q.target_entity_id WHERE q.id = %s FOR UPDATE OF q",
        (pk,),
    )
    if row is None:
        raise EditError(404, "not_found", f"No RTI request has the ID {pk!r}.")
    editor.allow(
        editor.ledger.fetch_required(
            "SELECT state_code FROM entity WHERE public_id = %s", (row[1],)
        )[0]
    )
    return tuple(row)


def _reference_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        raise bad("`request_reference` is our letter's number, up to 120 characters")
    if problem := personal_data_error(value):
        raise bad(f"`request_reference` {problem}")
    return checks.tidy(value)


def _code(field: r.Field, value: Any, what: str) -> str | None:
    if value is None:
        return None
    if value not in checks.allowed_codes(field):
        raise bad(f"`{what}` is one of the template's codes")
    return str(value)


def add_rti_request(editor: Editor, body: Any) -> dict[str, Any]:
    allowed = {
        "place_id",
        "topic_code",
        "dataset_code",
        "office",
        "text",
        "request_reference",
        "filed_on",
        "due_on",
    }
    given, _ = _body(body, allowed)
    if not given.get("place_id"):
        raise bad("`place_id` is required: the place whose record is asked for")
    place = editor.find_any(str(given["place_id"]))
    if place[2] not in _PLACES:
        raise bad(f"{place[1]!r} is a {place[2]}, not a place")
    editor.allow(place[3])
    topic = _code(_TOPICS, given.get("topic_code"), "topic_code")
    if topic is None:
        raise bad("`topic_code` is required")
    office = _text_map(given.get("office"), "office")
    text_map = _text_map(given.get("text"), "text")
    filed = _date(given.get("filed_on"), "filed_on")
    due = None
    if given.get("due_on") is not None:
        checked, problem = checks.check(r.Field("due_on", r.DATE, "Due"), given["due_on"])
        if problem:
            raise bad(f"`due_on` {problem}")
        due = date.fromisoformat(checked)
        if filed and due < filed:
            raise bad("`due_on` is before `filed_on`")
    found = editor.ledger.fetch_required(
        "INSERT INTO rti_request (target_entity_id, topic_code, dataset_code, request_reference, "
        "request_text, receiving_office_name, filed_on, due_on, workflow_state_code) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            place[0],
            topic,
            _code(_DATASETS, given.get("dataset_code"), "dataset_code"),
            _reference_text(given.get("request_reference")),
            json.dumps(text_map, ensure_ascii=False),
            json.dumps(office, ensure_ascii=False),
            filed,
            due,
            "filed" if filed else "prepared",
        ),
    )
    return _rti_row(editor, _rti(editor, str(found[0])))


def edit_rti_request(editor: Editor, pk: str, body: Any) -> dict[str, Any]:
    """Filing date, due date, appeal date, our reference, the dataset. A filing date moves a
    prepared request to filed; dates are never in the future."""
    allowed = {"filed_on", "due_on", "appeal_filed_on", "request_reference", "dataset_code"}
    given, _ = _body(body, allowed)
    row = _rti(editor, pk)
    if row[10] == "closed":
        raise EditError(409, "closed", "This RTI request is closed.")
    if not set(given) & allowed:
        raise bad("send at least one of: " + ", ".join(sorted(allowed)))
    filed = _date(given["filed_on"], "filed_on") if "filed_on" in given else row[7]
    if "filed_on" in given and filed is None and row[10] != "prepared":
        raise bad("a filed request keeps its filing date")
    due = row[8]
    if "due_on" in given:
        due = None
        if given["due_on"] is not None:
            checked, problem = checks.check(r.Field("due_on", r.DATE, "Due"), given["due_on"])
            if problem:
                raise bad(f"`due_on` {problem}")
            due = date.fromisoformat(checked)
    appeal = (
        _date(given["appeal_filed_on"], "appeal_filed_on") if "appeal_filed_on" in given else row[9]
    )
    if filed and due and due < filed:
        raise bad("`due_on` is before `filed_on`")
    if appeal and not filed:
        raise bad("an appeal follows a filed request: give `filed_on` first")
    if appeal and filed and appeal < filed:
        raise bad("`appeal_filed_on` is before `filed_on`")
    reference = (
        _reference_text(given["request_reference"]) if "request_reference" in given else row[4]
    )
    dataset = (
        _code(_DATASETS, given["dataset_code"], "dataset_code")
        if "dataset_code" in given
        else row[3]
    )
    state = row[10]
    if state == "prepared" and filed:
        state = "filed"
    editor.ledger.cursor.execute(
        "UPDATE rti_request SET filed_on = %s, due_on = %s, appeal_filed_on = %s, "
        "request_reference = %s, dataset_code = %s, workflow_state_code = %s WHERE id = %s",
        (filed, due, appeal, reference, dataset, state, row[0]),
    )
    return _rti_row(editor, _rti(editor, pk))


def add_rti_reply(editor: Editor, pk: str, body: Any) -> dict[str, Any]:
    """An official reply (its document is the source). A refusal closes the request."""
    given, request = _body(body, {"received_on", "outcome"}, source=True)
    row = _rti(editor, pk)
    if row[10] == "closed":
        raise EditError(409, "closed", "This RTI request is closed.")
    if row[7] is None:
        raise bad("a reply answers a filed request: give its `filed_on` first")
    if not request.source:
        raise bad("name the reply's document in `source`")
    outcome = given.get("outcome", "answered")
    if outcome not in RTI_OUTCOMES:
        raise bad(f"`outcome` is one of: {', '.join(RTI_OUTCOMES)}")
    received = _date(given.get("received_on"), "received_on")
    if received is None:
        raise bad("`received_on` is required")
    if received < row[7]:
        raise bad("`received_on` is before the request was filed")
    state = editor.ledger.fetch_required(
        "SELECT state_code FROM entity WHERE public_id = %s", (row[1],)
    )[0]
    source = editor.source(state, request.source)
    if editor.ledger.fetchone(
        "SELECT 1 FROM rti_reply WHERE rti_request_id = %s AND source_record_id = %s",
        (row[0], source.id),
    ):
        raise EditError(409, "exists", "This reply is already recorded.")
    editor.ledger.cursor.execute(
        "INSERT INTO rti_reply (rti_request_id, source_record_id, received_on) VALUES (%s, %s, %s)",
        (row[0], source.id, received),
    )
    closing = outcome == "refused"
    editor.ledger.cursor.execute(
        "UPDATE rti_request SET workflow_state_code = %s, closed_at = CASE WHEN %s THEN now() "
        "ELSE closed_at END WHERE id = %s",
        ("closed" if closing else "replied", closing, row[0]),
    )
    return _rti_row(editor, _rti(editor, pk))


def close_rti_request(editor: Editor, pk: str, body: Any) -> dict[str, Any]:
    _body(body, set())
    row = _rti(editor, pk)
    if row[10] == "closed":
        return {**_rti_row(editor, row), "changed": False}
    editor.ledger.cursor.execute(
        "UPDATE rti_request SET workflow_state_code = 'closed', closed_at = now() WHERE id = %s",
        (row[0],),
    )
    return {**_rti_row(editor, _rti(editor, pk)), "changed": True}
