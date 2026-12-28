"""The coverage register page (note N49, A32, D32): what PAP holds for each place, dataset by
dataset and period by period, in words a person can read.

    GET  /staff/v1/coverage/grid      places down the side, datasets across the top
    GET  /staff/v1/coverage?place=    one place: every dataset with its state and why
    PUT  /staff/v1/coverage           set a state for one or many places (?check=1 previews)

A period is a term or a year ("2025-30", "2026") or "current". It is stored in the existing
`coverage_key` column, part of the table's unique key, so no database change is needed. Rows
the collection sheet wrote before periods existed have the key "collection" and are read as
"current"; renaming them is a one-time data update, run only when asked.

A place without a row of its own inherits the state recorded for a place that contains it (its
local body, Assembly or Lok Sabha seat, or district), as the public pages do; the grid marks
such a cell as inherited and names where it comes from. Counts are worked out when asked and
never stored (rule 5).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date
from typing import Any
from uuid import UUID

from pap.shared.constants import (
    PLACE_ASSEMBLY,
    PLACE_DISTRICT,
    PLACE_LOCAL_BODY,
    PLACE_LOK_SABHA,
    PLACE_WARD,
)
from pap.staff import checks
from pap.staff import registry as r
from pap.staff.edits import DEFAULT_STATE, Editor, _today, bad
from pap.staff.labels import Labeler, list_options

CURRENT = "current"
LEGACY_CURRENT = "collection"  # rows written by the collection loader before periods
_PERIOD = re.compile(r"(?:19|20)\d{2}(?:-(?:\d{2}|(?:19|20)\d{2}))?")

STATES: dict[str, dict[str, str]] = {
    "available": {"label": "Available", "meaning": "We hold all of it."},
    "partial": {"label": "Partly available", "meaning": "We hold some of it."},
    "missing": {"label": "Missing", "meaning": "Nobody has published it, or we cannot find it."},
    "requested": {"label": "Requested by RTI", "meaning": "We asked for it under the RTI Act."},
    "not_added_yet": {
        "label": "Not added yet",
        "meaning": "It exists, but we have not entered it yet.",
    },
    "later_phase": {"label": "Later phase", "meaning": "Planned for a later phase."},
}
NOT_RECORDED = {"code": None, "label": "Not recorded", "meaning": "Nobody has recorded it yet."}

LEVELS = {
    "lok_sabha": PLACE_LOK_SABHA,
    "assembly": PLACE_ASSEMBLY,
    "district": PLACE_DISTRICT,
    "local_body": PLACE_LOCAL_BODY,
    "ward": PLACE_WARD,
}
LEVEL_LABELS = {
    PLACE_LOK_SABHA: "Lok Sabha seat",
    PLACE_ASSEMBLY: "Assembly seat",
    PLACE_DISTRICT: "District",
    PLACE_LOCAL_BODY: "Local body",
    PLACE_WARD: "Ward",
}
PLACE_KINDS = ("state", "district", "constituency", "local_body", "ward")
MAX_BULK = 500


# ---------------------------------------------------------------- small helpers


def datasets() -> list[dict[str, str]]:
    return list_options("coverage_dataset")


def _dataset_labels() -> dict[str, str]:
    return {d["code"]: d["label"] for d in datasets()}


def period_of(key: str | None) -> str:
    return CURRENT if key in (None, "", LEGACY_CURRENT, CURRENT) else str(key)


def period_label(period: str) -> str:
    return "Current" if period == CURRENT else period


def _keys(period: str) -> tuple[str, ...]:
    """The stored keys that mean this period."""
    return (CURRENT, LEGACY_CURRENT) if period == CURRENT else (period,)


def check_period(value: Any) -> str:
    if value in (None, ""):
        return CURRENT
    text = str(value).strip().lower()
    if text == CURRENT:
        return CURRENT
    if not _PERIOD.fullmatch(text):
        raise bad("`period` is `current`, a year such as `2026`, or a term such as `2025-30`")
    return text


def _state(code: str | None) -> dict[str, Any]:
    if code is None:
        return dict(NOT_RECORDED)
    return {"code": code, **STATES.get(code, {"label": code, "meaning": ""})}


def _page(params: Any) -> tuple[int, int]:
    try:
        page = int(params.get("page") or 1)
        size = int(params.get("page_size") or 50)
    except (TypeError, ValueError) as exc:
        raise bad("`page` and `page_size` are whole numbers") from exc
    if page < 1 or not 1 <= size <= 200:
        raise bad("`page` starts at 1 and `page_size` is 1 to 200")
    return page, size


# ---------------------------------------------------------------- places and what contains them


def _places(editor: Editor, params: Any) -> list[tuple[UUID, str, str, str]]:
    """(entity id, public id, place type, state) of the places the grid lists, in order."""
    where: list[str] = ["TRUE"]
    args: list[Any] = []
    level = params.get("level")
    if level:
        if level not in LEVELS:
            raise bad(f"`level` is one of: {', '.join(LEVELS)}")
        where.append("p.place_type_code = %s")
        args.append(LEVELS[level])
    if params.get("state"):
        where.append("p.state_code = %s")
        args.append(str(params["state"]))
    within = params.get("within")
    if within:
        inside = _inside(editor, editor.find_any(str(within)))
        where.append("p.entity_id = ANY(%s)")
        args.append(list(inside))
    q = str(params.get("q") or "").strip()
    if q:
        where.append("(p.name->>'en' ILIKE %s OR p.name->>'ml' ILIKE %s OR p.public_id = %s)")
        args += [f"%{q}%", f"%{q}%", q]
    sql = (
        "SELECT p.entity_id, p.public_id, p.place_type_code, p.state_code FROM place_current p "  # noqa: S608 - constant SQL fragments only
        f"WHERE {' AND '.join(where)} "
        "ORDER BY array_position(%s, p.place_type_code), p.eci_number NULLS LAST, "
        "p.name->>'en', p.ward_number NULLS LAST, p.public_id"
    )  # constant SQL fragments only; every value is a parameter
    editor.ledger.cursor.execute(
        sql,
        (*args, [PLACE_LOK_SABHA, PLACE_ASSEMBLY, PLACE_DISTRICT, PLACE_LOCAL_BODY, PLACE_WARD]),
    )
    return [(UUID(str(a)), b, c, d) for a, b, c, d in editor.ledger.cursor.fetchall()]


def _inside(editor: Editor, place: tuple[UUID, str, str, str]) -> set[UUID]:
    """The places directly inside one: a local body's wards, a Lok Sabha seat's Assembly
    seats, an Assembly seat's local bodies and wards, a district's local bodies."""
    cur = editor.ledger.cursor
    eid = place[0]
    kind = editor.ledger.fetchone(
        "SELECT place_type_code FROM place_current WHERE entity_id = %s", (eid,)
    )
    kind_code = kind[0] if kind else None
    if kind_code == PLACE_LOCAL_BODY:
        cur.execute("SELECT entity_id FROM place_current WHERE local_body_id = %s", (eid,))
    elif kind_code == PLACE_LOK_SABHA:
        cur.execute("SELECT entity_id FROM place_current WHERE parent_pc_id = %s", (eid,))
    elif kind_code == PLACE_ASSEMBLY:
        return {place for place, _ in _overlaps(editor, "assembly_seat_id", [eid])}
    elif kind_code == PLACE_DISTRICT:
        return {body for body, _ in _body_districts(editor, "district_id", [eid])}
    else:
        raise bad(f"{place[1]!r} has no places inside it that the register follows")
    return {UUID(str(row[0])) for row in cur.fetchall()}


def _links(editor: Editor, sql: str, ids: list[UUID], *, dated: bool) -> list[tuple[UUID, UUID]]:
    """The pairs a link table joins, without withdrawn links and, for dated links, without
    those that do not hold today: the same links the public pages follow."""
    editor.ledger.cursor.execute(sql, (ids,))
    found = [
        (UUID(str(link)), UUID(str(a)), UUID(str(b)))
        for link, a, b in editor.ledger.cursor.fetchall()
    ]
    gone = editor.withdrawn_among([link for link, _, _ in found])
    if dated and found:
        editor.ledger.cursor.execute(
            "SELECT DISTINCT ON (entity_id, field_key) entity_id, field_key, value #>> '{}' "
            "FROM claim WHERE field_key IN ('from_on', 'to_on') AND entity_id = ANY(%s) "
            "ORDER BY entity_id, field_key, valid_from DESC, chain_seq DESC",
            ([link for link, _, _ in found],),
        )
        today = _today().isoformat()
        for link, key, value in editor.ledger.cursor.fetchall():
            if value and (value <= today if key == "to_on" else value > today):
                gone.add(UUID(str(link)))
    return [(a, b) for link, a, b in found if link not in gone]


def _overlaps(editor: Editor, column: str, ids: list[UUID]) -> list[tuple[UUID, UUID]]:
    """(place, Assembly seat) pairs in use."""
    sql = f"SELECT id, place_id, assembly_seat_id FROM place_overlap WHERE {column} = ANY(%s)"  # noqa: S608 - a literal of this file
    return _links(editor, sql, ids, dated=False)


def _body_districts(editor: Editor, column: str, ids: list[UUID]) -> list[tuple[UUID, UUID]]:
    """(local body, district) pairs that hold today."""
    sql = f"SELECT id, local_body_id, district_id FROM local_body_district WHERE {column} = ANY(%s)"  # noqa: S608 - a literal of this file
    return _links(editor, sql, ids, dated=True)


def _containers(editor: Editor, ids: list[UUID]) -> dict[UUID, list[UUID]]:
    """For each place, the places that contain it, nearest first: a ward's local body, then
    the Assembly seats of the ward or its body, their Lok Sabha seats, then the district."""
    if not ids:
        return {}
    cur = editor.ledger.cursor
    cur.execute(
        "SELECT entity_id, place_type_code, local_body_id, parent_pc_id FROM place_current "
        "WHERE entity_id = ANY(%s)",
        (ids,),
    )
    rows = {UUID(str(e)): (t, lb, pc) for e, t, lb, pc in cur.fetchall()}
    bodies = {UUID(str(lb)) for t, lb, _ in rows.values() if lb}
    look = list(set(ids) | bodies)
    seats: dict[UUID, list[UUID]] = {}
    for place_id, seat in _overlaps(editor, "place_id", look):
        seats.setdefault(place_id, []).append(seat)
    all_seats = list({s for found in seats.values() for s in found})
    cur.execute(
        "SELECT entity_id, parent_pc_id FROM place_current WHERE entity_id = ANY(%s)", (all_seats,)
    )
    pcs = {UUID(str(e)): UUID(str(pc)) for e, pc in cur.fetchall() if pc}
    districts: dict[UUID, list[UUID]] = {}
    for body_of, district in _body_districts(editor, "local_body_id", look):
        districts.setdefault(body_of, []).append(district)
    out: dict[UUID, list[UUID]] = {}
    for eid, (kind, body, pc) in rows.items():
        chain: list[UUID] = []
        body_id = UUID(str(body)) if body else (eid if kind == PLACE_LOCAL_BODY else None)
        if body_id and body_id != eid:
            chain.append(body_id)
        own_seats = seats.get(eid) or (seats.get(body_id, []) if body_id else [])
        chain += own_seats
        chain += [pcs[s] for s in own_seats if s in pcs]
        if kind == PLACE_ASSEMBLY and pc:
            chain.append(UUID(str(pc)))
        if body_id:
            chain += districts.get(body_id, [])
        out[eid] = list(dict.fromkeys(c for c in chain if c != eid))
    return out


def _rows(editor: Editor, ids: list[UUID], period: str) -> dict[tuple[UUID, str], dict[str, Any]]:
    """The register's rows for these places and this period, by (place, dataset)."""
    if not ids:
        return {}
    editor.ledger.cursor.execute(
        "SELECT c.place_id, c.dataset_code, c.coverage_state_code, c.last_checked_at, "
        "c.coverage_key FROM coverage_entry c "
        "WHERE c.place_id = ANY(%s) AND c.coverage_key = ANY(%s)",
        (ids, list(_keys(period))),
    )
    out: dict[tuple[UUID, str], dict[str, Any]] = {}
    for place, dataset, state, checked, key in editor.ledger.cursor.fetchall():
        slot = (UUID(str(place)), dataset)
        held = out.get(slot)
        # an explicit "current" row wins over one the old loader wrote
        if held is None or (key == CURRENT and held["key"] != CURRENT):
            out[slot] = {"state": state, "checked": checked, "key": key}
    return out


def _holds(editor: Editor, ids: list[UUID]) -> dict[tuple[UUID, str], dict[str, Any]]:
    """What PAP holds, where it can be counted: a local body's wards and a district's or an
    Assembly seat's local bodies. Other datasets answer null rather than a guess."""
    if not ids:
        return {}
    cur = editor.ledger.cursor
    out: dict[tuple[UUID, str], dict[str, Any]] = {}
    cur.execute(
        "SELECT local_body_id, count(*) FROM place_current WHERE local_body_id = ANY(%s) "
        "GROUP BY local_body_id",
        (ids,),
    )
    for body, n in cur.fetchall():
        out[(UUID(str(body)), "wards")] = {"count": n, "what": "wards"}
    inside = Counter(district for _, district in _body_districts(editor, "district_id", ids))
    for district, n in inside.items():
        out[(district, "local_bodies")] = {"count": n, "what": "local bodies"}
    return out


# ---------------------------------------------------------------- the grid


def grid(editor: Editor, params: Any) -> dict[str, Any]:
    period = check_period(params.get("period"))
    labels = _dataset_labels()
    wanted = params.get("dataset")
    if wanted and wanted not in labels:
        raise bad("`dataset` is one of the coverage datasets (see `datasets`)")
    shown_sets = [wanted] if wanted else list(labels)
    want_state = params.get("coverage_state")
    if want_state and want_state not in STATES and want_state != "not_recorded":
        raise bad(f"`coverage_state` is one of: {', '.join([*STATES, 'not_recorded'])}")
    places = _places(editor, params)
    ids = [p[0] for p in places]
    chains = _containers(editor, ids)
    every = list({*ids, *(c for chain in chains.values() for c in chain)})
    rows = _rows(editor, every, period)
    holds = _holds(editor, ids)
    names = Labeler(editor.ledger.cursor)
    publics = {p[0]: p[1] for p in places}
    editor.ledger.cursor.execute("SELECT id, public_id FROM entity WHERE id = ANY(%s)", (every,))
    publics.update({UUID(str(a)): b for a, b in editor.ledger.cursor.fetchall()})
    names.prepare(publics.values())

    built: list[dict[str, Any]] = []
    summary = {code: dict.fromkeys([*STATES, "not_recorded"], 0) for code in shown_sets}
    for eid, public_id, kind, state_code in places:
        cells: dict[str, dict[str, Any]] = {}
        for code in shown_sets:
            own = rows.get((eid, code))
            source_place = None
            if own is None:
                for container in chains.get(eid, []):
                    if (container, code) in rows:
                        own, source_place = rows[(container, code)], container
                        break
            state = _state(own["state"] if own else None)
            cells[code] = {
                "state": state,
                "inherited": source_place is not None,
                "inherited_from": (
                    {
                        "id": publics.get(source_place),
                        "label": names.label(publics.get(source_place)),
                    }
                    if source_place
                    else None
                ),
                "last_checked_on": own["checked"].date().isoformat() if own else None,
                "holds": holds.get((eid, code)),
            }
            summary[code][state["code"] or "not_recorded"] += 1
        if want_state and not any(
            (c["state"]["code"] or "not_recorded") == want_state for c in cells.values()
        ):
            continue
        built.append(
            {
                "id": public_id,
                "label": names.label(public_id) or public_id,
                "level": {"code": kind, "label": LEVEL_LABELS.get(kind, kind)},
                "state_code": state_code,
                "cells": cells,
            }
        )
    page, size = _page(params)
    return {
        "period": {"code": period, "label": period_label(period)},
        "datasets": [{"code": c, "label": labels[c]} for c in shown_sets],
        "states": [{"code": c, **v} for c, v in STATES.items()]
        + [
            {
                "code": "not_recorded",
                "label": NOT_RECORDED["label"],
                "meaning": NOT_RECORDED["meaning"],
            }
        ],
        "summary": [
            {
                "dataset": {"code": c, "label": labels[c]},
                "counts": {s: n for s, n in summary[c].items() if n},
            }
            for c in shown_sets
        ],
        "periods": periods(editor),
        "total": len(built),
        "page": page,
        "page_size": size,
        "pages": max(1, -(-len(built) // size)),
        "places": built[(page - 1) * size : page * size],
    }


def periods(editor: Editor) -> list[dict[str, str]]:
    """Every period the register holds, current first, for the period drop-down."""
    editor.ledger.cursor.execute("SELECT DISTINCT coverage_key FROM coverage_entry")
    found = {period_of(row[0]) for row in editor.ledger.cursor.fetchall()} | {CURRENT}
    ordered = [CURRENT, *sorted(found - {CURRENT}, reverse=True)]
    return [{"code": p, "label": period_label(p)} for p in ordered]


# ---------------------------------------------------------------- one place


def place(editor: Editor, ref: str, params: Any = None) -> dict[str, Any]:
    params = params or {}
    found = editor.find_any(ref)
    if found[2] not in PLACE_KINDS:
        raise bad(f"{found[1]!r} is a {found[2]}, not a place")
    eid = found[0]
    cur = editor.ledger.cursor
    cur.execute(
        "SELECT c.dataset_code, c.coverage_key, c.coverage_state_code, c.last_checked_at, "
        "s.public_id, sc.title, sc.issuer_name, sc.document_on, sc.original_url, "
        "q.receiving_office_name, q.filed_on, q.due_on, q.workflow_state_code, q.closed_at, "
        "q.request_reference, c.rti_request_id "
        "FROM coverage_entry c "
        "LEFT JOIN entity s ON s.id = c.source_record_id "
        "LEFT JOIN source_current sc ON sc.entity_id = c.source_record_id "
        "LEFT JOIN rti_request q ON q.id = c.rti_request_id "
        "WHERE c.place_id = %s ORDER BY c.dataset_code, c.coverage_key",
        (eid,),
    )
    labels = _dataset_labels()
    own: dict[str, list[dict[str, Any]]] = {}
    for (
        dataset,
        key,
        state,
        checked,
        source_id,
        title,
        publisher,
        dated,
        link,
        office,
        filed,
        due,
        workflow,
        closed,
        rti_ref,
        rti_id,
    ) in cur.fetchall():
        period = period_of(key)
        own.setdefault(dataset, []).append(
            {
                "period": {"code": period, "label": period_label(period)},
                "state": _state(state),
                "last_checked_on": checked.date().isoformat() if checked else None,
                "last_checked_at": checked.isoformat() if checked else None,
                "source": _source_line(source_id, title, publisher, dated, link),
                "rti_request": _rti_line(rti_id, office, filed, due, workflow, closed, rti_ref),
            }
        )
    chain = _containers(editor, [eid]).get(eid, [])
    period = check_period(params.get("period"))
    inherited = _rows(editor, chain, period)
    publics = {}
    if chain:
        cur.execute("SELECT id, public_id FROM entity WHERE id = ANY(%s)", (chain,))
        publics = {UUID(str(a)): b for a, b in cur.fetchall()}
    names = Labeler(cur)
    names.prepare([found[1], *publics.values()])
    out = []
    for code, label in labels.items():
        entries = own.get(code, [])
        from_place = None
        if not any(e["period"]["code"] == period for e in entries):
            for container in chain:
                if (container, code) in inherited:
                    row = inherited[(container, code)]
                    from_place = {
                        "id": publics.get(container),
                        "label": names.label(publics.get(container)),
                        "state": _state(row["state"]),
                    }
                    break
        out.append(
            {
                "dataset": {"code": code, "label": label},
                "entries": entries,
                "inherited": from_place,
            }
        )
    return {
        "place": {"id": found[1], "label": names.label(found[1]) or found[1]},
        "period": {"code": period, "label": period_label(period)},
        "datasets": out,
        # the old list, kept for clients written before 20 December 2026
        "coverage": [
            {
                "dataset_code": code,
                "coverage_key": e["period"]["code"],
                "state": e["state"]["code"],
                "last_checked_at": e["last_checked_at"],
                "source_id": (e["source"] or {}).get("id"),
                "rti_request_id": (e["rti_request"] or {}).get("id"),
            }
            for code, entries in own.items()
            for e in entries
        ],
    }


def _source_line(source_id: Any, title: Any, publisher: Any, dated: Any, link: Any) -> Any:
    if not source_id:
        return None
    title_text = (title or {}).get("en") if isinstance(title, dict) else title
    parts = [p for p in (title_text, publisher, dated.strftime("%d-%m-%Y") if dated else None) if p]
    return {"id": source_id, "label": " · ".join(parts) or source_id, "link": link}


def _rti_line(
    rti_id: Any, office: Any, filed: Any, due: Any, workflow: Any, closed: Any, ref: Any
) -> Any:
    if not rti_id:
        return None
    if isinstance(office, str) and office.startswith("{"):
        office = json.loads(office)
    if isinstance(office, dict):
        office = office.get("en") or next(iter(office.values()), None)
    bits = [office or "RTI request"]
    if filed:
        bits.append(f"filed {filed.strftime('%d-%m-%Y')}")
    if due:
        bits.append(f"reply due {due.strftime('%d-%m-%Y')}")
    bits.append("closed" if closed else (workflow or "open").replace("_", " "))
    return {"id": str(rti_id), "label": ", ".join(bits), "reference": ref, "closed": bool(closed)}


# ---------------------------------------------------------------- setting coverage


def set_coverage(editor: Editor, body: Any, reason: str) -> dict[str, Any]:
    """One state for one dataset and period at one or many places, and optionally the places
    inside them. "Requested by RTI" names the request; a check date never moves back."""
    places = body.get("places") or ([body["place_id"]] if body.get("place_id") else [])
    if not isinstance(places, list) or not places:
        raise bad("name the place in `place_id`, or several in `places`")
    if len(places) > MAX_BULK:
        raise bad(f"at most {MAX_BULK} places at a time")
    dataset = body.get("dataset_code")
    if dataset not in _dataset_labels():
        raise bad("`dataset_code` is one of the coverage datasets")
    state = body.get("state")
    if state not in STATES:
        raise bad(f"`state` is one of: {', '.join(STATES)}")
    period = check_period(body.get("period"))
    warnings: list[dict[str, Any]] = []

    rti = None
    if body.get("rti_request_id"):
        wanted = str(body["rti_request_id"])
        found = (
            editor.ledger.fetchone(
                "SELECT id, closed_at FROM rti_request WHERE id::text = %s", (wanted,)
            )
            if re.fullmatch(r"[0-9a-f-]{36}", wanted)
            else None
        )
        if found is None:
            raise bad(f"no RTI request has the ID {wanted!r}")
        rti = found[0]
        if state == "requested" and found[1] is not None:
            warnings.append(
                {
                    "code": "rti_closed",
                    "field": "rti_request_id",
                    "message": "This RTI request is closed: what did the reply give?",
                }
            )
    if state == "requested" and rti is None:
        raise bad("a dataset requested by RTI names the request in `rti_request_id`")

    source = None
    if body.get("source_id"):
        found_source = editor.find_any(str(body["source_id"]))
        if found_source[2] != "source_record":
            raise bad(f"{found_source[1]!r} is a {found_source[2]}, not a source")
        source = found_source[0]
    elif isinstance(body.get("source"), dict):
        source = editor.source(DEFAULT_STATE, body["source"]).id

    checked = _today()
    if body.get("checked_on") is not None:
        value, problem = checks.check(r.Field("checked_on", r.DATE, "Checked"), body["checked_on"])
        if problem:
            raise bad(f"`checked_on` {problem}")
        checked = date.fromisoformat(value)
        if checked > _today():
            raise bad("`checked_on` is in the future")

    targets: list[tuple[UUID, str, str, str]] = []
    for ref in places:
        found_place = editor.find_any(str(ref))
        if found_place[2] not in PLACE_KINDS:
            raise bad(f"{found_place[1]!r} is a {found_place[2]}, not a place")
        editor.allow(found_place[3])
        targets.append(found_place)
    if body.get("include_inside"):
        extra: set[UUID] = set()
        for t in list(targets):
            extra |= _inside(editor, t)
        known = {t[0] for t in targets}
        if extra - known:
            editor.ledger.cursor.execute(
                "SELECT id, public_id, entity_type_code, state_code FROM entity WHERE id = ANY(%s)",
                (list(extra - known),),
            )
            targets += [(UUID(str(a)), b, c, d) for a, b, c, d in editor.ledger.cursor.fetchall()]
        if len(targets) > MAX_BULK:
            raise bad(f"at most {MAX_BULK} places at a time, the places inside included")
        warnings.append(
            {
                "code": "many_places",
                "field": "include_inside",
                "message": f"This sets {len(targets)} places.",
            }
        )

    key = CURRENT if period == CURRENT else period
    befores = _rows(editor, [t[0] for t in targets], period)
    changes = []
    for t in targets:
        before = befores.get((t[0], dataset))
        if before and before["state"] == state:
            warnings.append(
                {
                    "code": "same_state",
                    "field": "state",
                    "place": t[1],
                    "message": "This place already has this state.",
                }
            )
        if before and before["key"] == LEGACY_CURRENT and key == CURRENT:
            # move the old loader's row to the new key instead of keeping two "current" rows
            editor.ledger.cursor.execute(
                "UPDATE coverage_entry SET coverage_key = %s WHERE place_id = %s "
                "AND dataset_code = %s AND coverage_key = %s "
                "AND NOT EXISTS (SELECT 1 FROM coverage_entry x WHERE x.place_id = %s "
                "AND x.dataset_code = %s AND x.coverage_key = %s)",
                (CURRENT, t[0], dataset, LEGACY_CURRENT, t[0], dataset, CURRENT),
            )
        editor.ledger.cursor.execute(
            "INSERT INTO coverage_entry (place_id, dataset_code, coverage_key, "
            "coverage_state_code, rti_request_id, source_record_id, last_checked_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (place_id, dataset_code, coverage_key) DO UPDATE SET "
            "coverage_state_code = EXCLUDED.coverage_state_code, "
            "rti_request_id = EXCLUDED.rti_request_id, "
            "source_record_id = coalesce(EXCLUDED.source_record_id, "
            "coverage_entry.source_record_id), "
            "last_checked_at = GREATEST(coverage_entry.last_checked_at, EXCLUDED.last_checked_at)",
            (t[0], dataset, key, state, rti, source, checked),
        )
        changes.append(
            {
                "place": t[1],
                "before": _state(before["state"] if before else None),
                "after": _state(state),
            }
        )
    labeler = Labeler(editor.ledger.cursor)
    labeler.prepare([c["place"] for c in changes])
    for c in changes:
        c["label"] = labeler.label(c["place"]) or c["place"]
    first = changes[0]
    return {
        # the earlier single-place answer, kept as it was
        "place": first["place"],
        "dataset_code": dataset,
        "state": state,
        "saved_row": True,
        "period": {"code": period, "label": period_label(period)},
        "dataset": {"code": dataset, "label": _dataset_labels()[dataset]},
        "changes": changes,
        "warnings": warnings,
    }
