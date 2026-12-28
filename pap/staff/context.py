"""Links made by context, and the records a save suggests next (note N50, A33, D33).

    POST /staff/v1/records/{parent}/add/{kind}[?via=field]     add a record on its parent's page
    POST /staff/v1/records/{election}/contests/all-seats       one contest per seat (bulk)
    POST /staff/v1/records/{local body}/wards/range            wards from-to (bulk)

A record added from its parent's Edit form names the parent through the page address, never
through a typed ID: the server sets the parent field, and a different parent in the body is
refused (`wrong_parent`). Every add still cites a source and goes through warnings and the
preview like any add.

After a save the answer carries `next`: follow-on records the console offers in one click,
pre-filled, each as the request to send (method, path, body). Staff confirm each one through
its own preview; nothing is added by itself. The suggestions:
- a candidacy saved as won: the office term it leads to (post, House term, party, start date
  and how it began filled in where PAP holds them);
- a new general election: one contest for every seat of its type, as one bulk add;
- a new local body: wards 1 to N, as one bulk add.

Never suggested, never written without an explicit staff action and a document: a work linked
to a promise, a person merge, a place inside a seat, a criminal case.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from pap.ingest.ledger import IS_SHOWN
from pap.staff import registry as r
from pap.staff.edits import EditError, Editor, Record, bad
from pap.staff.labels import Labeler
from pap.staff.lists import sections_for

MAX_BULK = 500
# The post a seat's winner holds, by the seat's place type and seat type.
SEAT_ROLES: dict[tuple[str, Any], str] = {
    ("constituency", "ac"): "mla",
    ("constituency", "pc"): "mp",
}
WARD_ROLES = ("councillor", "ward_member")


def _latest(editor: Editor, entity_id: Any, field: str) -> Any:
    row = editor.ledger.fetchone(
        "SELECT value #>> '{}' FROM claim c WHERE c.entity_id = %s AND c.field_key = %s "
        "ORDER BY valid_from DESC, chain_seq DESC LIMIT 1",
        (entity_id, field),
    )
    return row[0] if row else None


def _source_of(editor: Editor, entity_id: Any) -> dict[str, Any] | None:
    """The source the triggering record's newest value cites: the follow-on's default."""
    row = editor.ledger.fetchone(
        "SELECT s.hash12 FROM claim c JOIN source_current s ON s.entity_id = c.source_record_id "
        "WHERE c.entity_id = %s ORDER BY c.created_at DESC, c.chain_seq DESC LIMIT 1",
        (entity_id,),
    )
    return {"id": row[0]} if row and row[0] else None


def _path(public_id: str, tail: str = "") -> str:
    return f"/staff/v1/records/{quote(public_id, safe='')}{tail}"


# ---------------------------------------------------------------- adding on the parent's page


def parent_field(parent: Record, kind: r.Kind, via: str | None) -> str:
    """The field of `kind` that names a record of the parent's kind."""
    fields = [s.via for s in sections_for(parent.kind) if s.kind == kind.code]
    if not fields:
        raise bad(f"a {kind.label} is not added on a {parent.kind.label}'s page")
    if via:
        if via not in fields:
            raise bad(f"`via` is one of: {', '.join(fields)}")
        return via
    if len(fields) > 1:
        raise bad(f"say which field names the parent in `via`: {', '.join(fields)}")
    return fields[0]


def with_parent(parent: Record, kind: r.Kind, body: Any, via: str | None) -> dict[str, Any]:
    """The add's body with the parent set from the page."""
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    key = parent_field(parent, kind, via)
    values = body.get("values") or {}
    if not isinstance(values, dict):
        raise bad("`values` is an object")
    given = values.get(key)
    if given not in (None, "", parent.public_id, str(parent.entity_id)):
        raise EditError(
            400,
            "wrong_parent",
            f"This page adds to {parent.public_id}; `{key}` names another record.",
            {"field": key, "parent": parent.public_id},
        )
    return {**body, "values": {**values, key: parent.public_id}}


# ---------------------------------------------------------------- follow-on suggestions


def _post_for_seat(editor: Editor, seat: str) -> str | None:
    try:
        found = editor.find_any(seat)
    except EditError:
        return None
    seat_type = None
    if found[2] == "constituency":
        row = editor.ledger.fetchone(
            "SELECT seat_type_code FROM constituency WHERE id = %s", (found[0],)
        )
        seat_type = row[0] if row else None
    roles = (
        [SEAT_ROLES[(found[2], seat_type)]]
        if (found[2], seat_type) in SEAT_ROLES
        else list(WARD_ROLES)
        if found[2] == "ward"
        else []
    )
    if not roles:
        return None
    row = editor.ledger.fetchone(
        "SELECT e.public_id FROM post p JOIN entity e ON e.id = p.id "
        "WHERE p.place_id = %s AND p.role_code = ANY(%s) ORDER BY p.role_code LIMIT 1",
        (found[0], roles),
    )
    return row[0] if row else None


def _house_term_of(editor: Editor, election: str) -> str | None:
    row = editor.ledger.fetchone(
        "SELECT e.public_id FROM claim c JOIN entity e ON e.id = c.entity_id "  # noqa: S608 - constant SQL only
        "WHERE e.entity_type_code = 'legislature_term' AND c.field_key = 'election_id' "
        "AND c.value #>> '{}' = %s AND " + IS_SHOWN + " LIMIT 1",
        (election,),
    )
    return row[0] if row else None


OFFICE_TERM_FIELDS = {"post_id": "post", "legislature_term_id": "House or council term"}


def _won_candidacy(editor: Editor, record: Record, labels: Labeler) -> list[dict[str, Any]]:
    if _latest(editor, record.entity_id, "result") != "won":
        return []
    row = editor.ledger.fetchone(
        "SELECT ce.public_id, ee.public_id, se.public_id, pe.public_id, el.election_type_code "
        "FROM candidacy c JOIN contest k ON k.id = c.contest_id "
        "JOIN entity ce ON ce.id = k.id JOIN entity ee ON ee.id = k.election_id "
        "JOIN entity se ON se.id = k.seat_id JOIN entity pe ON pe.id = c.person_id "
        "JOIN election el ON el.id = k.election_id WHERE c.id = %s",
        (record.entity_id,),
    )
    if row is None:
        return []
    _contest, election, seat, person, election_type = row
    election_id = editor.find(election).entity_id
    values: dict[str, Any] = {
        "person_id": person,
        "start_kind_code": "by_election" if str(election_type).endswith("_bye") else "elected",
    }
    post = _post_for_seat(editor, seat)
    if post:
        values["post_id"] = post
    house = _house_term_of(editor, election)
    if house:
        values["legislature_term_id"] = house
    party = _latest(editor, record.entity_id, "party_id")
    if party:
        values["party_id"] = party
    counted = _latest(editor, election_id, "count_on")
    if counted:
        values["start_on"] = counted
    missing = [k for k in ("post_id", "legislature_term_id") if k not in values]
    labels.prepare([person, seat, post or "", house or ""])
    return [
        {
            "action": "add_office_term",
            "label": f"Add the office term {labels.label(person) or person} won "
            f"({labels.label(seat) or seat})",
            "method": "POST",
            "path": _path(person, "/add/office_term"),
            "body": {"values": values, "source": _source_of(editor, record.entity_id)},
            "missing": missing,
            "note": "Check the post and the House term"
            + (
                "; PAP holds no "
                + " or ".join(OFFICE_TERM_FIELDS[k] for k in missing)
                + " for it yet, so add that first."
                if missing
                else "."
            )
            + " The source defaults to the one the candidacy cites; add a reason.",
        }
    ]


def _general_election(editor: Editor, record: Record) -> list[dict[str, Any]]:
    row = editor.ledger.fetchone(
        "SELECT election_type_code FROM election WHERE id = %s", (record.entity_id,)
    )
    if row is None or not str(row[0]).endswith("_general"):
        return []
    seats = len(_seats_for(editor, record))
    if not seats:
        return []
    return [
        {
            "action": "add_contests_for_all_seats",
            "label": f"Add a contest for each of its {seats} seats",
            "method": "POST",
            "path": _path(record.public_id, "/contests/all-seats"),
            "body": {"source": _source_of(editor, record.entity_id)},
            "note": "One contest per seat, in one confirmed step. Figures are added later.",
        }
    ]


def _new_local_body(editor: Editor, record: Record) -> list[dict[str, Any]]:
    return [
        {
            "action": "add_wards",
            "label": "Add its wards, numbered from 1",
            "method": "POST",
            "path": _path(record.public_id, "/wards/range"),
            "body": {
                "from": 1,
                "to": None,
                "delimitation_year": None,
                "source": _source_of(editor, record.entity_id),
            },
            "note": "Give the last ward number and the delimitation year from the order.",
        }
    ]


def suggestions(editor: Editor, kind: r.Kind, public_id: str, created: bool) -> list[Any]:
    """The follow-on records a save offers (`next`)."""
    record = editor.find(public_id)
    labels = Labeler(editor.ledger.cursor)
    if kind.code == "candidacy":
        return _won_candidacy(editor, record, labels)
    if kind.code == "election" and created:
        return _general_election(editor, record)
    if kind.code == "local_body" and created:
        return _new_local_body(editor, record)
    return []


# ---------------------------------------------------------------- bulk follow-ons


def _seats_for(editor: Editor, election: Record) -> list[str]:
    """Every live seat an election's contests are held in: its seat type, its state, and the
    delimitation in force that year (the latest one not after it; for wards, of each local
    body), so an older or a later set of seats never joins the election."""
    row = editor.ledger.fetchone(
        "SELECT election_type_code FROM election WHERE id = %s", (election.entity_id,)
    )
    if row is None or row[0] not in r.ELECTION_KINDS:
        return []
    seat_type = r.ELECTION_KINDS[row[0]][1]
    polled = re.search(r"/(\d{4})-\d{2}/", election.public_id)  # the poll month is in its ID
    if polled is None:
        return []
    year = int(polled.group(1))
    if seat_type == "ward":
        sql = (
            "SELECT p.public_id FROM place_current p JOIN ward w ON w.id = p.entity_id "
            "WHERE w.state_code = %s AND w.delimitation_year = (SELECT max(o.delimitation_year) "
            "FROM ward o JOIN place_current x ON x.entity_id = o.id "
            "WHERE o.local_body_id = w.local_body_id AND o.delimitation_year <= %s) "
            "ORDER BY p.public_id"
        )
        args: tuple[Any, ...] = (election.state, year)
    else:
        sql = (
            "SELECT p.public_id FROM place_current p JOIN constituency s ON s.id = p.entity_id "
            "WHERE s.seat_type_code = %s AND s.state_code = %s AND s.delimitation_year = "
            "(SELECT max(o.delimitation_year) FROM constituency o "
            "JOIN place_current x ON x.entity_id = o.id WHERE o.seat_type_code = s.seat_type_code "
            "AND o.state_code = s.state_code AND o.delimitation_year <= %s) "
            "ORDER BY p.eci_number, p.public_id"
        )
        args = (seat_type, election.state, year)
    editor.ledger.cursor.execute(sql, args)
    return [row[0] for row in editor.ledger.cursor.fetchall()]


def _bulk(
    editor: Editor, kind: r.Kind, rows: list[dict[str, Any]], body: dict[str, Any]
) -> dict[str, Any]:
    """Add every row with one source and reason, all or nothing; rows that exist already are
    counted, not added again."""
    if len(rows) > MAX_BULK:
        raise bad(f"at most {MAX_BULK} records at a time")
    added, existing = [], []
    for values in rows:
        try:
            result = editor.create(
                kind, {"values": values, "source": body.get("source"), "reason": body.get("reason")}
            )
        except EditError as error:
            found = (error.details or {}).get("id") if error.details else None
            if error.code == "exists" and found:
                existing.append(found)
                continue
            raise EditError(
                error.status, error.code, f"Nothing was added: {error.message}", error.details
            ) from error
        added.append(result["id"])
    labels = Labeler(editor.ledger.cursor)
    labels.prepare(added + existing)
    return {
        "kind": kind.code,
        "added": [{"id": i, "label": labels.label(i) or i} for i in added],
        "already_there": [{"id": i, "label": labels.label(i) or i} for i in existing],
    }


def contests_for_all_seats(editor: Editor, ref: str, body: Any) -> dict[str, Any]:
    """A contest for each seat that has none, up to MAX_BULK in one request. `remaining` says
    how many seats still wait: send the same request again until it is 0."""
    election = editor.find(ref)
    if election.kind.code != "election":
        raise bad(f"{election.public_id!r} is not an election")
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    seats = _seats_for(editor, election)
    if not seats:
        raise bad("PAP holds no seats of this election's type in its state yet")
    editor.ledger.cursor.execute(
        "SELECT se.public_id, ce.public_id FROM contest k JOIN entity se ON se.id = k.seat_id "
        "JOIN entity ce ON ce.id = k.id WHERE k.election_id = %s",
        (election.entity_id,),
    )
    held = dict(editor.ledger.cursor.fetchall())
    waiting = [seat for seat in seats if seat not in held]
    rows = [{"election_id": election.public_id, "seat_id": seat} for seat in waiting[:MAX_BULK]]
    result = _bulk(editor, r.KINDS["contest"], rows, body)
    there = [held[seat] for seat in seats if seat in held]
    labels = Labeler(editor.ledger.cursor)
    labels.prepare(there)
    result["already_there"] += [{"id": i, "label": labels.label(i) or i} for i in there]
    return {
        "election": election.public_id,
        **result,
        "remaining": len(waiting) - len(rows),
    }


def wards_range(editor: Editor, ref: str, body: Any) -> dict[str, Any]:
    body_record = editor.find(ref)
    if body_record.kind.code != "local_body":
        raise bad(f"{body_record.public_id!r} is not a local body")
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    try:
        first, last = int(body.get("from") or 1), int(body["to"])
        year = int(body["delimitation_year"])
    except (KeyError, TypeError, ValueError) as exc:
        raise bad("give whole numbers `from`, `to` and `delimitation_year`") from exc
    if not 1 <= first <= last or last - first >= MAX_BULK:
        raise bad(f"`from` and `to` run from 1 upwards, at most {MAX_BULK} wards")
    rows = [
        {"local_body_id": body_record.public_id, "ward_number": n, "delimitation_year": year}
        for n in range(first, last + 1)
    ]
    return {"local_body": body_record.public_id, **_bulk(editor, r.KINDS["ward"], rows, body)}
