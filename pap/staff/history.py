"""The change history of a record and of the records attached to it (notes N52, A37, D37).

    GET /staff/v1/records/{id}/history

Every change is already kept: claims are appended, never overwritten (rule 7), Verified is a
`claim_event`, merges are in `merge_log`. This reads them into one timeline, newest first,
with readable names for records, fields and values. Who made a change is shown by role or
service, never by name (staff names stay private).
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any
from uuid import UUID

from pap.ingest.projector import WITHDRAWN
from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import Editor, bad
from pap.staff.lists import Lists, paging, sections_for

CHANGES = ("added", "changed", "cleared", "withdrawn", "restored", "verified", "merged",
           "merge_reversed")  # fmt: skip
MAX_RECORDS = 5000


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _date(raw: Any, name: str) -> date | None:
    if raw in (None, ""):
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise bad(f"`{name}` is a date as YYYY-MM-DD") from exc


def _family(
    lists: Lists, kind: r.Kind, public_id: str, include: str
) -> dict[UUID, tuple[str, r.Kind]]:
    """The record and, unless include=self, every record in its sections (and a person's
    affidavits and images, which hang one step further)."""
    found = lists.facts.entities([public_id])[public_id]
    out: dict[UUID, tuple[str, r.Kind]] = {found[0]: (found[1], kind)}
    if include == "self":
        return out
    for section in sections_for(kind):
        child = r.KINDS[section.kind]
        for item in lists.items(child, (section.via, public_id)):
            out[item.entity_id] = (item.public_id, child)
            if child.code == "candidacy":
                for affidavit in lists.items(
                    r.KINDS["affidavit"], ("candidacy_id", item.public_id)
                ):
                    out[affidavit.entity_id] = (affidavit.public_id, affidavit.kind)
        if len(out) > MAX_RECORDS:
            raise bad("this record has too many attached records to list; use include=self")
    lists.cursor.execute(
        "SELECT e.id, e.public_id FROM entity_image i JOIN entity e ON e.id = i.id "
        "WHERE i.subject_id = %s",
        (found[0],),
    )
    for eid, pid in lists.cursor.fetchall():
        out[UUID(str(eid))] = (pid, r.KINDS["entity_image"])
    return out


def _who(cursor: Any, user_ids: set[str]) -> dict[str, str]:
    """A service name, or the person's current roles ("editor, checker"); never a name."""
    if not user_ids:
        return {}
    cursor.execute(
        "SELECT u.id, u.service_key, string_agg(DISTINCT ro.code, ', ' ORDER BY ro.code) "
        'FROM "user" u LEFT JOIN user_link_role l ON l.user_id = u.id AND l.revoked_at IS NULL '
        "LEFT JOIN roles ro ON ro.id = l.role_id WHERE u.id = ANY(%s::uuid[]) "
        "GROUP BY u.id, u.service_key",
        (list(user_ids),),
    )
    return {str(uid): service or roles or "staff" for uid, service, roles in cursor.fetchall()}


def shown(lists: Lists, kind: r.Kind | None, key: str, value: Any) -> dict[str, Any] | None:
    """A stored value with a readable label when it is a link or a list value."""
    if value is None:
        return None
    f = kind.field(key) if kind else None
    out: dict[str, Any] = {"value": value}
    if f is not None and f.type == r.REF and value not in f.literals:
        out["label"] = lists.labels.label(value)
    elif f is not None and f.type == r.CODE:
        out["label"] = lb.code_label(f, value)
    return out


def history(editor: Editor, ref: str, params: Any) -> dict[str, Any]:
    record = editor.find(ref)
    include = params.get("include") or "sections"
    if include not in {"self", "sections"}:
        raise bad("`include` is self or sections")
    change = params.get("change")
    if change and change not in CHANGES:
        raise bad(f"`change` is one of: {', '.join(CHANGES)}")
    since, until = _date(params.get("from"), "from"), _date(params.get("to"), "to")
    want_kind, want_field = params.get("kind"), params.get("field")
    want_record = params.get("record")

    lists = Lists(editor)
    cursor = lists.cursor
    family = _family(lists, record.kind, record.public_id, include)
    ids = [str(eid) for eid in family]
    cursor.execute(
        "SELECT c.entity_id, c.field_key, c.id, c.value, c.valid_from, c.chain_seq, "
        "c.created_at, c.created_by, c.supersession_reason, c.source_kind_code, s.hash12, "
        "s.title ->> 'en' FROM claim c "
        "LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
        "WHERE c.entity_id = ANY(%s::uuid[]) ORDER BY c.entity_id, c.field_key, c.chain_seq",
        (ids,),
    )
    claims = cursor.fetchall()
    cursor.execute(
        "SELECT v.claim_id, v.created_at, v.created_by, v.reason, v.id FROM claim_event v "
        "JOIN claim c ON c.id = v.claim_id WHERE v.event_type_code = 'verified' "
        "AND c.entity_id = ANY(%s::uuid[])",
        (ids,),
    )
    verified = cursor.fetchall()
    merges: list[Any] = []
    if record.kind.code == "person":
        cursor.execute(
            "SELECT m.id, m.action_code, f.public_id, i.public_id, m.reason, m.created_at, "
            "m.created_by FROM merge_log m JOIN entity f ON f.id = m.from_person_id "
            "JOIN entity i ON i.id = m.into_person_id "
            "WHERE m.from_person_id = %s OR m.into_person_id = %s",
            (record.entity_id, record.entity_id),
        )
        merges = cursor.fetchall()

    who = _who(cursor, {str(c[7]) for c in claims if c[7]} | {str(v[2]) for v in verified if v[2]}
               | {str(m[6]) for m in merges if m[6]})  # fmt: skip
    lists.labels.prepare([pid for pid, _kind in family.values()])
    refs = set()
    for row in claims:
        kind = family[UUID(str(row[0]))][1]
        f = kind.field(row[1])
        if f is not None and f.type == r.REF and _json(row[3]) not in (None, ""):
            refs.add(str(_json(row[3])))
    lists.labels.prepare(refs)

    entries: list[dict[str, Any]] = []
    by_claim: dict[str, dict[str, Any]] = {}
    previous: dict[tuple[str, str], Any] = {}
    for eid, key, cid, value, vf, _seq, at, by, why, skind, hash12, title in claims:
        public_id, kind = family[UUID(str(eid))]
        value = _json(value)
        before = previous.get((str(eid), key), "__none__")
        previous[(str(eid), key)] = value
        if key == WITHDRAWN:
            kind_of_change = "withdrawn" if value is True else "restored"
            if value is not True and before == "__none__":
                continue  # a record added as live: nothing to show
        elif before == "__none__":
            kind_of_change = "added"
        elif value is None:
            kind_of_change = "cleared"
        else:
            kind_of_change = "changed"
        f = kind.field(key)
        entry = {
            "at": at.isoformat(),
            "change": kind_of_change,
            "record": public_id,
            "record_label": lists.labels.label(public_id),
            "kind": kind.code,
            "kind_label": kind.label,
            "field": key,
            "field_label": "Withdrawn" if key == WITHDRAWN else (f.label if f else key),
            "before": None if before == "__none__" else shown(lists, kind, key, before),
            "after": shown(lists, kind, key, value),
            "valid_from": vf.isoformat(),
            "reason": _json(why),
            "source": {"id": hash12, "title": title, "kind": skind} if hash12 else None,
            "claim_id": str(cid),
            "recorded_by": who.get(str(by), "staff") if by else "staff",
            "_order": str(cid),
        }
        entries.append(entry)
        by_claim[str(cid)] = entry
    for cid, at, by, why, event_id in verified:
        base = by_claim.get(str(cid))
        if base is None:
            continue
        entries.append(
            {
                **{
                    k: base[k]
                    for k in (
                        "record",
                        "record_label",
                        "kind",
                        "kind_label",
                        "field",
                        "field_label",
                        "claim_id",
                    )
                },
                "at": at.isoformat(),
                "change": "verified",
                "before": None,
                "after": base["after"],
                "valid_from": base["valid_from"],
                "reason": _json(why),
                "source": base["source"],
                "recorded_by": who.get(str(by), "staff") if by else "staff",
                "_order": str(event_id),
            }
        )
    for mid, action, from_id, into_id, why, at, by in merges:
        lists.labels.prepare([from_id, into_id])
        entries.append(
            {
                "at": at.isoformat(),
                "change": "merge_reversed" if "revers" in str(action) else "merged",
                "record": record.public_id,
                "record_label": lists.labels.label(record.public_id),
                "kind": "person",
                "kind_label": "Person",
                "field": None,
                "field_label": None,
                "before": {"value": from_id, "label": lists.labels.label(from_id)},
                "after": {"value": into_id, "label": lists.labels.label(into_id)},
                "valid_from": None,
                "reason": _json(why),
                "source": None,
                "merge_id": str(mid),
                "recorded_by": who.get(str(by), "staff") if by else "staff",
                "_order": str(mid),
            }
        )

    def keep(e: dict[str, Any]) -> bool:
        day = datetime.fromisoformat(e["at"]).date()
        return (
            (not change or e["change"] == change)
            and (not want_kind or e["kind"] == want_kind)
            and (not want_field or e["field"] == want_field)
            and (not want_record or e["record"] == want_record)
            and (since is None or day >= since)
            and (until is None or day <= until)
        )

    entries = [e for e in entries if keep(e)]
    # Newest first; IDs are UUIDv7 (time-ordered) and settle writes of the same moment.
    entries.sort(key=lambda e: (e["at"], e.pop("_order")), reverse=True)
    page, size = paging(params)
    return {
        "id": record.public_id,
        "label": lists.labels.label(record.public_id),
        "include": include,
        "records": len(family),
        "total": len(entries),
        "page": page,
        "page_size": size,
        "entries": entries[(page - 1) * size : page * size],
    }
