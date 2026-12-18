"""Official IDs of a record (external_id): list, add and retire (alter 0019).

An official ID (LGD code, SEC code, ECI number, Wikidata ID, an order number) is a join key:
the loaders find a record by it. A wrong mapping sends data to the wrong record, so staff can
retire it; it is never deleted (rule 7), and a retired mapping is never added back by a later
upload of the same sheet. A mapping staff add cites a source (rule 1) and carries a reason.

One key names one record: adding a key another live record already holds is refused (retire
that mapping first), so a lookup never has two answers.
"""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from pap.ingest import text
from pap.staff import checks
from pap.staff.edits import EditError, Editor, Record, _json, bad, parse_request

# Systems in use or planned (doc 4). A code already stored is accepted too.
KNOWN_SYSTEMS = (
    "eci",
    "eci_result_row",
    "kiifb",
    "ksmart",
    "lgd",
    "ocd_alias",
    "sansad",
    "sec_kerala_member",
    "sec_local_body",
    "sec_ward",
    "wikidata",
    "work_order_reference",
)
_SYSTEM = re.compile(r"[a-z][a-z0-9_]{1,40}")
MAX_KEY = 200


def _systems(editor: Editor) -> set[str]:
    editor.ledger.cursor.execute("SELECT DISTINCT system_code FROM external_id")
    return set(KNOWN_SYSTEMS) | {str(row[0]) for row in editor.ledger.cursor.fetchall()}


def listing(editor: Editor, record: Record) -> dict[str, Any]:
    editor.ledger.cursor.execute(
        "SELECT x.id, x.system_code, x.scope_key, x.external_key, x.created_at, s.hash12, "
        "x.reason, x.retired_at, x.retired_reason FROM external_id x "
        "LEFT JOIN source_current s ON s.entity_id = x.source_record_id "
        "WHERE x.entity_id = %s ORDER BY x.system_code, x.scope_key, x.created_at",
        (record.entity_id,),
    )
    rows = [
        {
            "external_id": str(xid),
            "system": system,
            "scope": scope or None,
            "key": key,
            "added_at": added.isoformat(),
            "source": hash12,
            "reason": _json(reason),
            "retired": retired is not None,
            "retired_at": retired.isoformat() if retired else None,
            "retired_reason": _json(why),
        }
        for xid, system, scope, key, added, hash12, reason, retired, why in (
            editor.ledger.cursor.fetchall()
        )
    ]
    return {"id": record.public_id, "kind": record.kind.code, "external_ids": rows}


def _plain(name: str, value: Any, required: bool) -> str:
    if value is None or value == "":
        if required:
            raise bad(f"give `{name}`")
        return ""
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise bad(f"`{name}` is text")
    cleaned = checks.tidy(str(value))
    if len(cleaned) > MAX_KEY:
        raise bad(f"`{name}` is longer than {MAX_KEY} characters")
    if problem := text.personal_data_error(cleaned):
        raise bad(f"`{name}` {problem}")
    return cleaned


def add(editor: Editor, record: Record, body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    fields = {"system", "key", "scope"}
    request = parse_request(
        {k: v for k, v in body.items() if k not in fields}, {"reason", "source"}
    )
    if not request.source:
        raise bad("an official ID needs a `source` (the document that gives it)")
    system = body.get("system")
    if not isinstance(system, str) or not _SYSTEM.fullmatch(system):
        raise bad("`system` is a lower-case code such as lgd, sec_local_body or wikidata")
    if system not in _systems(editor):
        raise bad(
            f"`system` {system!r} is not known; use one of: " + ", ".join(sorted(_systems(editor)))
        )
    key = _plain("key", body.get("key"), True)
    scope = _plain("scope", body.get("scope"), False)
    if editor.is_withdrawn(record):
        raise EditError(409, "withdrawn", "This record is withdrawn; restore it first.")
    editor.ledger.cursor.execute(
        "SELECT x.entity_id, e.public_id FROM external_id x JOIN entity e ON e.id = x.entity_id "
        "WHERE x.state_code = %s AND x.system_code = %s AND x.scope_key = %s "
        "AND x.external_key = %s AND x.retired_at IS NULL",
        (record.state, system, scope, key),
    )
    holders = editor.ledger.cursor.fetchall()
    if any(UUID(str(h[0])) == record.entity_id for h in holders):
        raise EditError(409, "exists", "This record already has this official ID.")
    if holders:
        raise EditError(
            409,
            "held_by",
            "Another record holds this official ID; retire that mapping first (one key names "
            "one record).",
            {"held_by": sorted(str(h[1]) for h in holders)},
        )
    source = editor.source(record.state, request.source)
    row = editor.ledger.fetch_required(
        "INSERT INTO external_id (state_code, entity_id, system_code, scope_key, external_key, "
        "source_record_id, reason) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            record.state,
            record.entity_id,
            system,
            scope,
            key,
            source.id,
            checks_json(request.reason),
        ),
    )
    editor.after_change(record)
    return {
        "id": record.public_id,
        "external_id": str(row[0]),
        "system": system,
        "scope": scope or None,
        "key": key,
        "source": source.hash12 or None,
        "changed": True,
    }


def retire(editor: Editor, external_id: UUID, body: Any) -> dict[str, Any]:
    request = parse_request(body or {}, {"reason"})
    found = editor.ledger.fetchone(
        "SELECT x.entity_id, x.retired_at, x.system_code, x.external_key FROM external_id x "
        "WHERE x.id = %s",
        (external_id,),
    )
    if found is None:
        raise EditError(404, "not_found", f"No official ID mapping {external_id}.")
    record = editor.find(str(found[0]))
    editor.lock(record)
    if found[1] is not None:
        return {"id": record.public_id, "external_id": str(external_id), "changed": False}
    editor.ledger.cursor.execute(
        "UPDATE external_id SET retired_at = now(), retired_by = pap_current_user_id(), "
        "retired_reason = %s WHERE id = %s AND retired_at IS NULL",
        (checks_json(request.reason), external_id),
    )
    editor.after_change(record)
    return {
        "id": record.public_id,
        "external_id": str(external_id),
        "system": found[2],
        "key": found[3],
        "retired": True,
        "changed": True,
    }


def checks_json(value: dict[str, str]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
