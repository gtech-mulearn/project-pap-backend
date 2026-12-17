"""The checker's Verified action (redesign of 4 December 2026; migration 0013).

    POST /staff/v1/records/{id}/verify    {fields?, expected?, reason?}
    GET  /staff/v1/unverified?kind=&limit=    records with values still showing "?"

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

from typing import TYPE_CHECKING, Any

from pap.shared.constants import VERIFIED_EVENT, WITHDRAWN
from pap.staff import registry as r
from pap.staff.edits import EditError, Record, bad, parse_request

if TYPE_CHECKING:
    from pap.staff.edits import Editor

DEFAULT_REASON = "Checked against the cited source."
MAX_LISTED = 200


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


def unverified(editor: Editor, kind_code: str | None, limit: Any) -> dict[str, Any]:
    """Records whose current values still show "?", the longest waiting first."""
    if kind_code is not None and r.kind_of(kind_code) is None:
        raise bad(f"no editable kind {kind_code!r}")
    try:
        size = int(limit) if limit not in (None, "") else 50
    except (TypeError, ValueError) as exc:
        raise bad("`limit` is a whole number") from exc
    if not 1 <= size <= MAX_LISTED:
        raise bad(f"`limit` is between 1 and {MAX_LISTED}")
    editor.ledger.cursor.execute(
        "SELECT e.public_id, e.entity_type_code, count(*), min(c.created_at) "
        "FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE c.field_key <> %s AND (%s::text IS NULL OR e.entity_type_code = %s) "
        "AND NOT EXISTS (SELECT 1 FROM claim n WHERE n.state_code = c.state_code "
        "AND n.supersedes_claim_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM claim_event v WHERE v.claim_id = c.id "
        "AND v.event_type_code = %s) "
        "GROUP BY e.public_id, e.entity_type_code ORDER BY min(c.created_at), e.public_id "
        "LIMIT %s",
        (WITHDRAWN, kind_code, kind_code, VERIFIED_EVENT, size + 1),
    )
    rows = editor.ledger.cursor.fetchall()
    return {
        "records": [
            {"id": pid, "kind": kind, "unverified": count, "waiting_since": at.isoformat()}
            for pid, kind, count, at in rows[:size]
        ],
        "more": len(rows) > size,
    }
