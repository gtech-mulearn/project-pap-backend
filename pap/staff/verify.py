"""The checker's Verified action (redesign of 4 December 2026; migration 0013).

    POST /staff/v1/records/{id}/verify    {fields?, expected?, reason?}
    GET  /staff/v1/unverified?kind=&page=&page_size=    records with values still showing "?"

A value goes live with a "?" when it is loaded or edited. A checker, who can see everything
the extractor loaded, clicks Verified: one `verified` event in claim_event, at most one per
claim, on the value shown now. A value a newer edit has replaced is never verified (the newer
value is what the checker must look at), and verifying again adds nothing. Without `fields`
every value shown on the record is verified; `expected` (field -> the claim ID the checker
saw) refuses the whole request when a value changed meanwhile.

Until sign-in exists every event is recorded as the staff console account (owner decision,
17 December 2026); the database does not compare the checker with the extractor.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pap.ingest.ledger import IS_SHOWN
from pap.shared.constants import VERIFIED_EVENT, WITHDRAWN
from pap.staff import registry as r
from pap.staff.edits import EditError, Record, bad, parse_request
from pap.staff.lists import Item, Lists, paging

if TYPE_CHECKING:
    from pap.staff.edits import Editor

DEFAULT_REASON = "Checked against the cited source."
MAX_LISTED = 200
MAX_PAGE = 1_000_000  # far past any real page, and small enough for the database's OFFSET


def verify(editor: Editor, record: Record, body: Any) -> dict[str, Any]:
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    fields = body.get("fields")
    request = parse_request(
        {"reason": DEFAULT_REASON, **{k: v for k, v in body.items() if k != "fields"}},
        {"reason", "expected"},
    )
    if editor.is_withdrawn(record):
        raise EditError(409, "withdrawn", "A withdrawn record is not verified; restore it first.")
    shown = {k: s for k, s in editor.claims(record).items() if k != WITHDRAWN}
    if fields is None:
        chosen = sorted(shown)
    else:
        if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
            raise bad("`fields` is a list of field keys")
        missing = sorted({f for f in fields if f not in shown})
        if missing:
            raise bad(
                "these fields show no value to verify: " + ", ".join(missing),
                {"not_shown": missing},
            )
        chosen = list(dict.fromkeys(fields))
    if not chosen:
        raise bad("this record shows no value to verify")
    changed = {
        key: str(shown[key].claim_id)
        for key, seen in request.expected.items()
        if key in shown and str(shown[key].claim_id) != seen
    }
    gone = sorted(k for k in request.expected if k not in shown)
    if changed or gone:
        raise EditError(
            409,
            "changed_meanwhile",
            "A value changed after you opened the record; look again before verifying.",
            {"now_shown": changed, "no_longer_shown": gone},
        )
    verified, already = [], []
    for key in chosen:
        if editor.ledger.verify(record.state, [shown[key].claim_id], request.reason):
            verified.append(key)
        else:
            already.append(key)
    if verified:
        editor.after_change(record)
    return {
        "id": record.public_id,
        "kind": record.kind.code,
        "verified": verified,
        "already_verified": already,
        "claims": {key: str(shown[key].claim_id) for key in chosen},
    }


# Records a checker can act on: of a kind the console opens, not withdrawn, not merged into
# another person, and in a state the checker covers. Without this, "verify all" would pick the
# same records every time, skip them, and never reach the rest.
_CAN_VERIFY = (
    "e.entity_type_code = ANY(%s) AND (%s::text[] IS NULL OR e.state_code = ANY(%s)) "
    "AND NOT EXISTS (SELECT 1 FROM person_redirect p WHERE p.retired_person_id = e.id) "
    "AND NOT EXISTS (SELECT 1 FROM claim w WHERE w.state_code = c.state_code "
    "AND w.entity_id = c.entity_id AND w.field_key = %s AND w.value = 'true'::jsonb "
    "AND NOT EXISTS (SELECT 1 FROM claim n WHERE n.state_code = w.state_code "
    "AND n.entity_id = w.entity_id AND n.field_key = w.field_key "
    "AND (n.valid_from, n.chain_seq) > (w.valid_from, w.chain_seq))) "
)


def _can_verify(editor: Editor) -> tuple[Any, ...]:
    """The values of _CAN_VERIFY."""
    states = editor.allowed_states()
    return (list(r.KINDS), states, states, WITHDRAWN)


# The values a checker still has to look at, one group per record. "Verify all" and the list
# share it, so they never disagree on what is waiting.
_WAITING = (
    "FROM claim c JOIN entity e ON e.id = c.entity_id "  # noqa: S608 - constant SQL only
    "WHERE c.field_key <> %s AND (%s::text IS NULL OR e.entity_type_code = %s) "
    "AND " + _CAN_VERIFY + "AND " + IS_SHOWN + " "
    "AND NOT EXISTS (SELECT 1 FROM claim_event v WHERE v.claim_id = c.id "
    "AND v.event_type_code = %s) "
    "GROUP BY e.id "
)
_LONGEST_FIRST = "ORDER BY min(c.created_at), e.public_id "


def _waiting(editor: Editor, kind_code: str | None) -> tuple[Any, ...]:
    """The values of _WAITING."""
    if kind_code is not None and r.kind_of(kind_code) is None:
        raise bad(f"no editable kind {kind_code!r}")
    return (WITHDRAWN, kind_code, kind_code, *_can_verify(editor), VERIFIED_EVENT)


def _page(params: Any) -> tuple[int, int]:
    """`page` and `page_size`, or the older `limit` (the first page of that size)."""
    limit = params.get("limit")
    if limit in (None, ""):
        page, size = paging(params)
        if page > MAX_PAGE:
            raise bad(f"`page` is at most {MAX_PAGE}")
        return page, size
    if params.get("page") or params.get("page_size"):
        raise bad("send either `limit`, or `page` and `page_size`")
    try:
        size = int(limit)
    except (TypeError, ValueError) as exc:
        raise bad("`limit` is a whole number") from exc
    if not 1 <= size <= MAX_LISTED:
        raise bad(f"`limit` is between 1 and {MAX_LISTED}")
    return 1, size


def unverified(editor: Editor, params: Any) -> dict[str, Any]:
    """Records whose current values still show "?", the longest waiting first, in pages.

    Each row names the record and carries only its waiting values, shaped as in the kind
    tables: their claim IDs go back as `expected` when the checker verifies."""
    values = _waiting(editor, params.get("kind") or None)
    page, size = _page(params)
    cursor = editor.ledger.cursor
    cursor.execute(
        "SELECT e.id, e.public_id, e.entity_type_code, e.state_code, count(*), "
        "min(c.created_at), count(*) OVER () " + _WAITING + _LONGEST_FIRST + "LIMIT %s OFFSET %s",
        (*values, size, (page - 1) * size),
    )
    rows = cursor.fetchall()
    if rows:
        total = int(rows[0][6])
    elif page == 1:
        total = 0
    else:  # past the last page: no row carries the total
        cursor.execute(
            "SELECT count(*) FROM (SELECT e.id " + _WAITING + ") waiting",  # noqa: S608 - constant SQL only
            values,
        )
        total = int(cursor.fetchone()[0])
    items = _items(editor, rows)
    return {
        "total": total,
        "page": page,
        "page_size": size,
        "pages": max(1, math.ceil(total / size)),
        "more": page * size < total,
        "records": [
            {
                "id": public_id,
                "kind": kind,
                "label": items[public_id][0],
                "state": state,
                "unverified": count,
                "waiting_since": since.isoformat(),
                "values": items[public_id][1],
            }
            for _id, public_id, kind, state, count, since, _total in rows
        ],
    }


def _items(editor: Editor, rows: list[Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Public ID -> (label, waiting values), read in batches: one read per kind on the page."""
    lists = Lists(editor)
    by_kind: dict[str, list[tuple[UUID, str, str]]] = {}
    for entity_id, public_id, kind, state, *_rest in rows:
        by_kind.setdefault(kind, []).append((UUID(str(entity_id)), public_id, state))
    items: list[Item] = []
    for code, found in by_kind.items():
        kind = r.KINDS[code]
        values, claims = lists.facts.values(kind, [entity_id for entity_id, _, _ in found])
        items.extend(
            Item(entity_id, public_id, kind, state, values[entity_id], claims.get(entity_id, {}))
            for entity_id, public_id, state in found
        )
    lists.label_items(items)
    return {item.public_id: (item.label, _waiting_values(lists, item)) for item in items}


def _waiting_values(lists: Lists, item: Item) -> dict[str, Any]:
    out = {}
    for key, claim in item.claims.items():
        if key == WITHDRAWN or claim["verified"]:
            continue
        f = item.kind.field(key)
        # A value the forms do not show (no such field) is still counted and verified.
        out[key] = (
            lists.value(f, item)
            if f is not None
            else {k: v for k, v in claim.items() if k != "publishable"}
        )
    return out


MAX_BULK = 500


def bulk_verify(editor: Editor, body: Any) -> dict[str, Any]:
    """Verify many records in one go (note N42, A28).

    `items` is a list of {id, fields?, expected?} (the rows a checker ticked), or `all` is
    {kind?} for every record still showing "?" (up to 500, the longest waiting first).
    Each value still gets its own Verified event by the signed-in checker. A record that
    changed since the page loaded, was withdrawn, or lies outside the checker's states is
    skipped and listed with the reason; the rest are verified. With ?check=1 nothing is saved.
    """
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    unknown = sorted(set(body) - {"items", "all", "reason"})
    if unknown:
        raise bad("unknown keys: " + ", ".join(unknown))
    reason = body.get("reason") or DEFAULT_REASON
    if "items" in body and "all" in body:
        raise bad("send either `items` or `all`, not both")
    if "all" in body:
        scope = body["all"] if isinstance(body["all"], dict) else None
        if scope is None:
            raise bad('`all` is an object, such as {"kind": "person"} or {}')
        ids, more = waiting_ids(editor, scope.get("kind") or None, MAX_BULK)
        items: list[Any] = [{"id": pid} for pid in ids]
    else:
        items = body.get("items")  # type: ignore[assignment]
        more = False
        if not isinstance(items, list) or not items:
            raise bad("`items` is a non-empty list of {id, fields?, expected?}")
        if len(items) > MAX_BULK:
            raise bad(f"at most {MAX_BULK} records at a time")
    done: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise bad("each item is an object with an `id`")
        try:
            record = editor.find(item["id"])
        except EditError as error:
            skipped.append({"id": item["id"], "reason": error.code, "message": error.message})
            continue
        if record.public_id in seen:
            continue
        seen.add(record.public_id)
        request = {k: v for k, v in item.items() if k in ("fields", "expected")}
        try:
            editor.lock(record)
            result = verify(editor, record, {**request, "reason": reason})
        except EditError as error:
            skipped.append(
                {
                    "id": record.public_id,
                    "kind": record.kind.code,
                    "reason": error.code,
                    "message": error.message,
                    **({"details": error.details} if error.details else {}),
                }
            )
            continue
        done.append(result)
    return {
        "verified_records": len([d for d in done if d["verified"]]),
        "verified_values": sum(len(d["verified"]) for d in done),
        "already_verified_values": sum(len(d["already_verified"]) for d in done),
        "skipped_records": len(skipped),
        "more": more,
        "records": done,
        "skipped": skipped,
    }


def waiting_ids(editor: Editor, kind_code: str | None, size: int) -> tuple[list[str], bool]:
    """Public IDs of up to `size` records still showing "?", the longest waiting first."""
    values = _waiting(editor, kind_code)
    editor.ledger.cursor.execute(
        "SELECT e.public_id " + _WAITING + _LONGEST_FIRST + "LIMIT %s",
        (*values, size + 1),
    )
    found = [str(row[0]) for row in editor.ledger.cursor.fetchall()]
    return found[:size], len(found) > size
