"""The activity log: everything done on the platform, newest first, and who did it.

    GET /staff/v1/activity     (admins only)

Nothing new is stored. Every action already leaves a row: a value is a claim, Verified is a
`claim_event`, merges are in `merge_log`, sign-ins and account changes in `auth_event`, and
settings and map uploads are append-only tables. This reads them as one list. Admins see
staff names here; a record's own history (pap/staff/history.py) shows only the role (D37).

Topics, body type labels, the coverage register, readers' reports and RTI requests change in
place: only their latest change is known, so those entries say `last_change_only`. Nothing a
reader wrote, and no contact detail, is read here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django.utils import timezone

from pap.ingest.projector import WITHDRAWN
from pap.shared.constants import VERIFIED_EVENT
from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import Editor, bad
from pap.staff.history import shown
from pap.staff.lists import Lists, paging

AREAS = {
    "records": "Records",
    "uploads": "Uploads",
    "registers": "Registers and readers' messages",
    "settings": "Settings",
    "accounts": "Staff accounts",
}
# Sign-in events the account's owner did themselves; auth_event names no actor for them.
# A failed sign-in stays without a name: nobody knows who typed it.
_BY_OWNER = "('sign_in_ok', 'recovery_code_used')"

# area -> action -> label.
ACTIONS: dict[str, dict[str, str]] = {
    "records": {
        "added": "Value added",
        "changed": "Value changed",
        "cleared": "Value cleared",
        "withdrawn": "Record withdrawn",
        "restored": "Record restored",
        "verified": "Value verified",
        "merged": "People merged",
        "merge_reversed": "Merge reversed",
        "official_id_added": "Official ID added",
        "official_id_retired": "Official ID retired",
    },
    "uploads": {
        "data_loaded": "Data loaded",
        "live_sheet_imported": "Live spreadsheet imported",
        "live_sheet_failed": "Live spreadsheet import failed",
        "map_shapes_uploaded": "Map shapes uploaded",
        "map_shapes_published": "Map shapes published",
        "map_shapes_taken_back": "Map shapes taken back",
    },
    "registers": {
        "topic_added": "Topic added",
        "topic_changed": "Topic changed",
        "body_type_changed": "Local body type label changed",
        "coverage_changed": "Coverage register changed",
        "merge_case_resolved": "Merge case resolved",
        "report_handled": "Reader's message handled",
        "report_replied": "Reply written to a reader",
        "reader_blocked": "Reader blocked",
        "rti_added": "RTI request added",
        "rti_changed": "RTI request changed",
    },
    "settings": {
        "reader_feature_switched": "Reader feature switched",
        "map_setting_changed": "Map setting changed",
    },
    "accounts": {
        code: lb.humanise(code)
        for code in (
            "sign_in_ok", "sign_in_failed", "locked", "mfa_failed", "recovery_code_used",
            "signed_out", "refresh_reused", "password_changed", "password_reset_by_admin",
            "mfa_enrolled", "mfa_reset_by_admin", "user_created", "user_updated",
            "user_deactivated", "user_reactivated", "role_granted", "role_revoked",
        )
    }
    | {"sign_in_ok": "Signed in", "mfa_failed": "2FA code refused",
       "mfa_enrolled": "2FA turned on", "mfa_reset_by_admin": "2FA reset by admin",
       "refresh_reused": "Old sign-in token reused"},
}  # fmt: skip
LABELS = {action: label for actions in ACTIONS.values() for action, label in actions.items()}
AREA_OF = {action: area for area, actions in ACTIONS.items() for action in actions}

# One row per action: at, id, source table, action, who, state, record type.
# The first `withdrawn: false` of a record says it was added as live: nothing to show.
_STREAMS: dict[str, tuple[str, ...]] = {
    "records": (
        "SELECT c.created_at AS at, c.id, 'claim' AS src, CASE "  # noqa: S608 - constants only
        f"WHEN c.field_key = '{WITHDRAWN}' AND c.value = 'true'::jsonb THEN 'withdrawn' "
        f"WHEN c.field_key = '{WITHDRAWN}' THEN 'restored' WHEN c.chain_seq = 1 THEN 'added' "
        "WHEN c.value = 'null'::jsonb THEN 'cleared' ELSE 'changed' END AS action, "
        "c.created_by AS who, c.state_code AS state, c.entity_id AS entity FROM claim c "
        f"WHERE NOT (c.field_key = '{WITHDRAWN}' AND c.chain_seq = 1 "
        "AND c.value <> 'true'::jsonb)",
        "SELECT v.created_at, v.id, 'verified', 'verified', v.created_by, v.state_code, "  # noqa: S608 - constants only
        "c.entity_id FROM claim_event v JOIN claim c ON c.id = v.claim_id "
        f"AND c.state_code = v.state_code WHERE v.event_type_code = '{VERIFIED_EVENT}'",
        "SELECT m.created_at, m.id, 'merge', CASE m.action_code WHEN 'merge' THEN 'merged' "
        "ELSE 'merge_reversed' END, m.created_by, e.state_code, m.from_person_id "
        "FROM merge_log m JOIN entity e ON e.id = m.from_person_id",
        "SELECT created_at, id, 'external_id', 'official_id_added', created_by, state_code, "
        "entity_id FROM external_id",
        "SELECT retired_at, id, 'external_id', 'official_id_retired', retired_by, state_code, "
        "entity_id FROM external_id WHERE retired_at IS NOT NULL",
    ),
    "uploads": (
        "SELECT created_at, id, 'batch', 'data_loaded', created_by, NULL, NULL::uuid "
        "FROM import_batch",
        "SELECT created_at, id, 'live_import', CASE outcome_code WHEN 'imported' "
        "THEN 'live_sheet_imported' ELSE 'live_sheet_failed' END, created_by, state_code, "
        "NULL::uuid FROM import_run",
        "SELECT created_at, id, 'map_upload', 'map_shapes_uploaded', created_by, state_code, "
        "NULL::uuid FROM map_upload",
        "SELECT v.created_at, v.id, 'map_event', 'map_shapes_' || v.event_code, v.created_by, "
        "u.state_code, NULL::uuid FROM map_upload_event v JOIN map_upload u ON u.id = v.upload_id",
    ),
    "registers": (
        "SELECT created_at, id, 'topic', 'topic_added', created_by, NULL, NULL::uuid FROM topic",
        "SELECT updated_at, id, 'topic', 'topic_changed', updated_by, NULL, NULL::uuid "
        "FROM topic WHERE updated_at IS NOT NULL",
        "SELECT updated_at, id, 'body_type', 'body_type_changed', updated_by, NULL, NULL::uuid "
        "FROM local_body_type WHERE updated_at IS NOT NULL",
        "SELECT c.updated_at, c.id, 'coverage', 'coverage_changed', c.updated_by, e.state_code, "
        "c.place_id FROM coverage_entry c JOIN entity e ON e.id = c.place_id "
        "WHERE c.updated_at IS NOT NULL",
        "SELECT resolved_at, id, 'merge_case', 'merge_case_resolved', resolved_by_user_id, NULL, "
        "resolved_person_id FROM merge_queue_item WHERE resolved_at IS NOT NULL",
        "SELECT updated_at, id, 'report', 'report_handled', updated_by, NULL, NULL::uuid "
        "FROM report WHERE updated_at IS NOT NULL AND workflow_state_code <> 'received'",
        "SELECT created_at, id, 'reply', 'report_replied', created_by, NULL, NULL::uuid "
        "FROM report_reply",
        "SELECT blocked_at, id, 'reader', 'reader_blocked', blocked_by, NULL, NULL::uuid "
        "FROM reader WHERE blocked_at IS NOT NULL",
        "SELECT q.created_at, q.id, 'rti', 'rti_added', q.created_by, e.state_code, "
        "q.target_entity_id FROM rti_request q JOIN entity e ON e.id = q.target_entity_id",
        "SELECT q.updated_at, q.id, 'rti', 'rti_changed', q.updated_by, e.state_code, "
        "q.target_entity_id FROM rti_request q JOIN entity e ON e.id = q.target_entity_id "
        "WHERE q.updated_at IS NOT NULL",
    ),
    "settings": (
        "SELECT created_at, id, 'switch', 'reader_feature_switched', created_by, NULL, "
        "NULL::uuid FROM feature_switch",
        "SELECT created_at, id, 'map_setting', 'map_setting_changed', created_by, state_code, "
        "NULL::uuid FROM map_setting",
    ),
    "accounts": (
        "SELECT created_at, id, 'auth', event_code, "  # noqa: S608 - constants only
        f"CASE WHEN event_code IN {_BY_OWNER} THEN coalesce(actor_id, user_id) "
        "ELSE actor_id END, NULL, NULL::uuid FROM auth_event",
    ),
}
_LAST_CHANGE_ONLY = {
    "topic_changed", "body_type_changed", "coverage_changed", "report_handled",
    "reader_blocked", "rti_changed",
}  # fmt: skip


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _day(raw: Any, name: str, *, end: bool = False) -> datetime | None:
    """The start (or, for `to`, the end) of a day in India, where the dates are read."""
    if raw in (None, ""):
        return None
    try:
        day = date.fromisoformat(str(raw))
        return timezone.make_aware(datetime.combine(day + timedelta(days=int(end)), time.min))
    except (ValueError, OverflowError) as exc:
        raise bad(f"`{name}` is a date as YYYY-MM-DD") from exc


def _account(cursor: Any, raw: str) -> str:
    """The account a `by` filter names: its username, service key or ID."""
    cursor.execute(
        'SELECT id FROM "user" WHERE username = lower(%s) OR service_key = lower(%s) '
        "OR id::text = lower(%s)",
        (raw, raw, raw),
    )
    row = cursor.fetchone()
    if row is None:
        raise bad("`by` is a staff username, a service name or an account ID")
    return str(row[0])


def _filters(cursor: Any, params: Any) -> tuple[str, str, list[Any]]:
    """The streams to read, and the conditions on them with their values."""
    area, action = params.get("area"), params.get("action")
    if area and area not in AREAS:
        raise bad(f"`area` is one of: {', '.join(AREAS)}")
    if action and action not in AREA_OF:
        raise bad(f"`action` is one of: {', '.join(AREA_OF)}")
    if area and action and AREA_OF[action] != area:
        raise bad(f"`action` {action} belongs to the area {AREA_OF[action]}")
    area = area or (AREA_OF[action] if action else None)
    kind = params.get("kind")
    if kind and kind not in r.KINDS:
        raise bad("`kind` is a record kind from GET /staff/v1/kinds")
    by_kind = params.get("by_kind")
    if by_kind and by_kind not in {"person", "service"}:
        raise bad("`by_kind` is person or service")
    since, until = _day(params.get("from"), "from"), _day(params.get("to"), "to", end=True)

    where, values = ["true"], []
    for condition, value in (
        ("a.at >= %s", since),
        ("a.at < %s", until),
        ("a.action = %s", action),
        ("a.state = %s", params.get("state")),
        ("a.who = %s", _account(cursor, params["by"]) if params.get("by") else None),
        (
            'a.who IN (SELECT id FROM "user" WHERE account_kind_code = %s)',
            {"person": "human", "service": "service"}.get(by_kind or ""),
        ),
        ("a.entity IN (SELECT id FROM entity WHERE entity_type_code = %s)", kind),
    ):
        if value:
            where.append(condition)
            values.append(value)
    wanted = [sql for name, parts in _STREAMS.items() if area in (None, name) for sql in parts]
    if "AS at" not in wanted[0]:  # the first part names the columns
        wanted.insert(0, _STREAMS["records"][0] + " AND false")
    return " UNION ALL ".join(wanted), " AND ".join(where), values


def activity(editor: Editor, params: Any) -> dict[str, Any]:
    page, size = paging(params)
    lists = Lists(editor)
    cursor = lists.cursor
    streams, where, values = _filters(cursor, params)
    cursor.execute(f"SELECT count(*) FROM ({streams}) a WHERE {where}", values)  # noqa: S608 - constant SQL only
    total = int(cursor.fetchone()[0])
    cursor.execute(
        "SELECT a.at, a.id, a.src, a.action, a.who, a.state "  # noqa: S608 - constant SQL only
        f"FROM ({streams}) a WHERE {where} ORDER BY a.at DESC, a.id DESC, a.action DESC "
        "LIMIT %s OFFSET %s",
        [*values, size, (page - 1) * size],
    )
    rows = cursor.fetchall()

    ids: dict[str, set[str]] = defaultdict(set)
    for _at, rid, src, *_rest in rows:
        ids[src].add(str(rid))
    details = {src: _READERS[src](lists, list(wanted)) for src, wanted in ids.items()}
    who = _people(cursor, {str(row[4]) for row in rows if row[4]})
    entries = []
    for at, rid, src, action, by, state in rows:
        found = details[src].get(str(rid), {})
        if action == "official_id_added":
            found = {**found, "reason": found.get("added_reason")}
        entries.append(
            {
                "id": str(rid),
                "at": at.isoformat(),
                "area": AREA_OF[action],
                "action": action,
                "action_label": LABELS[action],
                "by": who.get(str(by)) if by else None,
                "state": state,
                "subject": found.get("subject"),
                "field": found.get("field"),
                "before": None if src == "verified" else found.get("before"),
                "after": found.get("after"),
                "reason": found.get("reason"),
                "source": found.get("source"),
                "claim_id": found.get("claim_id"),
                "details": found.get("details") or {},
                "last_change_only": action in _LAST_CHANGE_ONLY,
            }
        )
    return {
        "total": total,
        "page": page,
        "page_size": size,
        "entries": entries,
        "options": {
            "areas": [
                {
                    "code": area,
                    "label": label,
                    "actions": [{"code": c, "label": t} for c, t in ACTIONS[area].items()],
                }
                for area, label in AREAS.items()
            ]
        },
    }


def _people(cursor: Any, ids: set[str]) -> dict[str, dict[str, Any]]:
    """Who did it: a staff member by name, or one of our own service accounts."""
    if not ids:
        return {}
    cursor.execute(
        "SELECT id, account_kind_code, username, service_key, display_name "
        'FROM "user" WHERE id = ANY(%s::uuid[])',
        (list(ids),),
    )
    return {
        str(uid): {
            "id": str(uid),
            "kind": "person" if kind == "human" else "service",
            "username": username or service,
            "name": name,
        }
        for uid, kind, username, service, name in cursor.fetchall()
    }


# ---------------------------------------------------------------- what each row says
# Each reader takes the IDs of one page and answers, per ID, the parts of its entry.


def _subject(kind: str, kind_label: str, ref: Any, label: Any) -> dict[str, Any]:
    return {"kind": kind, "kind_label": kind_label, "id": ref, "label": label}


def _record(lists: Lists, public_id: str | None, type_code: str | None) -> dict[str, Any] | None:
    if public_id is None or type_code is None:
        return None
    kind = r.kind_of(type_code)
    label = kind.label if kind else lb.humanise(type_code)
    return _subject(type_code, label, public_id, lists.labels.label(public_id))


_CLAIMS = (
    "SELECT {key}, c.field_key, c.value, p.value, p.id, c.supersession_reason, {reason}, "
    "c.source_kind_code, s.hash12, s.title ->> 'en', c.id, e.public_id, e.entity_type_code "
    "FROM {start} JOIN entity e ON e.id = c.entity_id "
    "LEFT JOIN claim p ON p.state_code = c.state_code AND p.entity_id = c.entity_id "
    "AND p.field_key = c.field_key AND p.chain_seq = c.chain_seq - 1 "
    "LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
    "WHERE {key} = ANY(%s::uuid[])"
)


def _values(lists: Lists, query: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    lists.cursor.execute(query, (ids,))
    rows = lists.cursor.fetchall()
    refs = {row[11] for row in rows}
    for row in rows:
        kind = r.kind_of(row[12])
        f = kind.field(row[1]) if kind else None
        if f is not None and f.type == r.REF:
            refs |= {str(v) for v in (_json(row[2]), _json(row[3])) if v not in (None, "")}
    lists.labels.prepare(refs)
    out = {}
    for rid, key, value, before, had, why, event_why, skind, hash12, title, cid, pid, code in rows:
        kind = r.kind_of(code)
        f = kind.field(key) if kind else None
        out[str(rid)] = {
            "subject": _record(lists, pid, code),
            "field": {
                "key": key,
                "label": "Withdrawn" if key == WITHDRAWN else (f.label if f else key),
            },
            "before": shown(lists, kind, key, _json(before)) if had else None,
            "after": shown(lists, kind, key, _json(value)),
            "reason": _json(event_why) if str(rid) != str(cid) else _json(why),
            "source": {"id": hash12, "title": title, "kind": skind} if hash12 else None,
            "claim_id": str(cid),
        }
    return out


def _claims(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    query = _CLAIMS.format(key="c.id", reason="NULL::jsonb", start="claim c")
    return _values(lists, query, ids)


def _verified(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    start = "claim_event v JOIN claim c ON c.id = v.claim_id AND c.state_code = v.state_code"
    return _values(lists, _CLAIMS.format(key="v.id", reason="v.reason", start=start), ids)


def _merges(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    lists.cursor.execute(
        "SELECT m.id, f.public_id, i.public_id, m.reason FROM merge_log m "
        "JOIN entity f ON f.id = m.from_person_id JOIN entity i ON i.id = m.into_person_id "
        "WHERE m.id = ANY(%s::uuid[])",
        (ids,),
    )
    rows = lists.cursor.fetchall()
    lists.labels.prepare({ref for row in rows for ref in row[1:3]})
    return {
        str(rid): {
            "subject": _record(lists, gone, "person"),
            "before": {"value": gone, "label": lists.labels.label(gone)},
            "after": {"value": kept, "label": lists.labels.label(kept)},
            "reason": _json(why),
        }
        for rid, gone, kept, why in rows
    }


def _external_ids(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    lists.cursor.execute(
        "SELECT x.id, e.public_id, e.entity_type_code, x.system_code, x.external_key, x.reason, "
        "x.retired_reason FROM external_id x JOIN entity e ON e.id = x.entity_id "
        "WHERE x.id = ANY(%s::uuid[])",
        (ids,),
    )
    rows = lists.cursor.fetchall()
    lists.labels.prepare({row[1] for row in rows})
    return {
        str(rid): {
            "subject": _record(lists, pid, code),
            "added_reason": _json(why),
            "reason": _json(retired),
            "details": {"system": system, "official_id": key},
        }
        for rid, pid, code, system, key, why, retired in rows
    }


def _linked(
    lists: Lists, query: str, ids: list[str], names: tuple[str, ...]
) -> dict[str, dict[str, Any]]:
    """Rows about a record: ID, public ID, type, then one value per name in `names`."""
    lists.cursor.execute(query, (ids,))
    rows = lists.cursor.fetchall()
    lists.labels.prepare({row[1] for row in rows if row[1]})
    return {
        str(row[0]): {
            "subject": _record(lists, row[1], row[2]),
            "details": dict(zip(names, row[3:], strict=True)),
        }
        for row in rows
    }


def _coverage(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    return _linked(
        lists,
        "SELECT c.id, e.public_id, e.entity_type_code, c.dataset_code, c.coverage_key, "
        "c.coverage_state_code FROM coverage_entry c JOIN entity e ON e.id = c.place_id "
        "WHERE c.id = ANY(%s::uuid[])",
        ids,
        ("dataset", "period", "state_now"),
    )


def _rti(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    return _linked(
        lists,
        "SELECT q.id, e.public_id, e.entity_type_code, q.id::text, q.request_reference, "
        "q.workflow_state_code FROM rti_request q JOIN entity e ON e.id = q.target_entity_id "
        "WHERE q.id = ANY(%s::uuid[])",
        ids,
        ("rti_request", "reference", "state_now"),
    )


def _merge_cases(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    return _linked(
        lists,
        "SELECT q.id, e.public_id, e.entity_type_code, q.resolution_code FROM merge_queue_item q "
        "LEFT JOIN entity e ON e.id = q.resolved_person_id WHERE q.id = ANY(%s::uuid[])",
        ids,
        ("resolution",),
    )


def _rows(
    kind: str, kind_label: str, query: str, names: tuple[str, ...] = (), *, reason: bool = False
) -> Any:
    """A reader for rows that name no record: ID, reference, label, then `names` (with the
    reason last when there is one)."""

    def read(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
        lists.cursor.execute(query, (ids,))
        out = {}
        for row in lists.cursor.fetchall():
            rest = [_plain(v) for v in row[3:]]
            why = _json(rest.pop()) if reason else None
            out[str(row[0])] = {
                "subject": _subject(kind, kind_label, _plain(row[1]), row[2]),
                "reason": why,
                "details": dict(zip(names, rest, strict=True)),
            }
        return out

    return read


def _plain(value: Any) -> Any:
    return str(value) if isinstance(value, UUID) else value


def _settings(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    """A map setting with the value it had before (settings are append-only)."""
    lists.cursor.execute(
        "SELECT m.id, m.code, m.value, m.reason, (SELECT p.value FROM map_setting p "
        "WHERE p.state_code = m.state_code AND p.code = m.code AND p.id < m.id "
        "ORDER BY p.id DESC LIMIT 1) FROM map_setting m WHERE m.id = ANY(%s::uuid[])",
        (ids,),
    )
    return {
        str(rid): {
            "subject": _subject("map_setting", "Map setting", code, lb.humanise(code)),
            "before": None if before is None else {"value": _json(before)},
            "after": {"value": _json(value)},
            "reason": _json(why),
        }
        for rid, code, value, why, before in lists.cursor.fetchall()
    }


def _switches(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    lists.cursor.execute(
        "SELECT id, code, is_on FROM feature_switch WHERE id = ANY(%s::uuid[])", (ids,)
    )
    return {
        str(rid): {
            "subject": _subject("reader_feature", "Reader feature", code, lb.humanise(code)),
            "after": {"value": on, "label": "On" if on else "Off"},
        }
        for rid, code, on in lists.cursor.fetchall()
    }


def _auth(lists: Lists, ids: list[str]) -> dict[str, dict[str, Any]]:
    lists.cursor.execute(
        "SELECT a.id, u.id, coalesce(u.username, u.display_name), a.details "
        'FROM auth_event a LEFT JOIN "user" u ON u.id = a.user_id WHERE a.id = ANY(%s::uuid[])',
        (ids,),
    )
    out = {}
    for rid, uid, name, raw in lists.cursor.fetchall():
        more = _json(raw) or {}
        why = more.pop("reason", None)
        if not isinstance(why, dict):  # a code such as "locked", not a person's words
            more, why = ({**more, "cause": why} if why else more), None
        out[str(rid)] = {
            "subject": _subject("staff_account", "Staff account", str(uid), name) if uid else None,
            "reason": why,
            "details": more,
        }
    return out


_READERS: dict[str, Any] = {
    "claim": _claims,
    "verified": _verified,
    "merge": _merges,
    "external_id": _external_ids,
    "batch": _rows(
        "import_batch",
        "Data load",
        "SELECT b.id, b.id, coalesce((SELECT string_agg(f.original_file_name, ', ' ORDER BY f.id) "
        "FROM import_batch_file f WHERE f.batch_id = b.id), b.batch_key), "
        "b.workflow_state_code FROM import_batch b WHERE b.id = ANY(%s::uuid[])",
        ("state_now",),
    ),
    "live_import": _rows(
        "import_run",
        "Live spreadsheet import",
        "SELECT id, id, sheet_name, (summary ->> 'new')::int, (summary ->> 'updated')::int, "
        "(summary ->> 'rejected')::int, problem FROM import_run WHERE id = ANY(%s::uuid[])",
        ("added", "updated", "left_out", "problem"),
    ),
    "map_upload": _rows(
        "map_upload",
        "Map upload",
        "SELECT id, id, file_name, level_code, version_key, reason FROM map_upload "
        "WHERE id = ANY(%s::uuid[])",
        ("level", "version"),
        reason=True,
    ),
    "map_event": _rows(
        "map_upload",
        "Map upload",
        "SELECT v.id, u.id, u.file_name, u.level_code, u.version_key, v.reason "
        "FROM map_upload_event v JOIN map_upload u ON u.id = v.upload_id "
        "WHERE v.id = ANY(%s::uuid[])",
        ("level", "version"),
        reason=True,
    ),
    "topic": _rows(
        "topic",
        "Topic",
        "SELECT id, code, label ->> 'en' FROM topic WHERE id = ANY(%s::uuid[])",
    ),
    "body_type": _rows(
        "local_body_type",
        "Local body type",
        "SELECT id, code, label ->> 'en' FROM local_body_type WHERE id = ANY(%s::uuid[])",
    ),
    "coverage": _coverage,
    "merge_case": _merge_cases,
    "report": _rows(
        "report",
        "Reader's message",
        "SELECT id, public_reference, public_reference, report_type_code, workflow_state_code, "
        "resolution_code FROM report WHERE id = ANY(%s::uuid[])",
        ("type", "state_now", "resolution"),
    ),
    "reply": _rows(
        "report",
        "Reader's message",
        "SELECT y.id, t.public_reference, t.public_reference, y.delivery_code "
        "FROM report_reply y JOIN report t ON t.id = y.report_id WHERE y.id = ANY(%s::uuid[])",
        ("delivery",),
    ),
    "reader": _rows(
        "reader", "Reader", "SELECT id, id, 'Reader' FROM reader WHERE id = ANY(%s::uuid[])"
    ),
    "rti": _rti,
    "switch": _switches,
    "map_setting": _settings,
    "auth": _auth,
}
