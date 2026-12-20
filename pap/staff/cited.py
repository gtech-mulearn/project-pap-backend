"""Where a source is cited (note N45, A30): every record and field whose claims name it,
with readable labels, so staff can check a source before they change or reuse it."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import Editor, bad
from pap.staff.lists import Lists, paging

_HASH12 = re.compile(r"[0-9a-f]{12}")


def cited_by(editor: Editor, ref: str, params: Any) -> dict[str, Any]:
    if _HASH12.fullmatch(ref.strip()):  # the short ID of a source page
        row = editor.ledger.fetchone(
            "SELECT public_id FROM source_current WHERE hash12 = %s", (ref.strip(),)
        )
        ref = str(row[0]) if row else ref
    record = editor.find(ref)
    if record.kind.code != "source_record":
        raise bad("only a source record is cited; open a source")
    lists = Lists(editor)
    cursor = editor.ledger.cursor
    cursor.execute(
        "SELECT c.entity_id, e.public_id, e.entity_type_code, c.field_key, count(*), "
        "max(c.created_at) FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE c.source_record_id = %s AND c.entity_id <> %s "
        "GROUP BY 1, 2, 3, 4 ORDER BY 6 DESC, 2, 4",
        (record.entity_id, record.entity_id),
    )
    grouped: dict[UUID, dict[str, Any]] = {}
    for entity_id, public_id, kind_code, field_key, count, latest in cursor.fetchall():
        eid = UUID(str(entity_id))
        kind = r.KINDS.get(kind_code)
        entry = grouped.setdefault(
            eid,
            {
                "id": public_id,
                "kind": kind_code,
                "kind_label": kind.label if kind else lb.humanise(kind_code),
                "label": None,
                "fields": [],
                "claims": 0,
                "latest": latest.isoformat() if latest else None,
            },
        )
        field = kind.field(field_key) if kind else None
        entry["fields"].append(
            {"key": field_key, "label": field.label if field else lb.humanise(field_key)}
        )
        entry["claims"] += int(count)
    wanted_kind = params.get("kind")
    rows = [g for g in grouped.values() if not wanted_kind or g["kind"] == wanted_kind]
    page, size = paging(params)
    shown = rows[(page - 1) * size : page * size]
    lists.labels.prepare({g["id"] for g in shown})
    for g in shown:
        g["label"] = lists.labels.label(g["id"]) or g["kind_label"]
    kinds: dict[str, int] = {}
    for g in grouped.values():
        kinds[g["kind"]] = kinds.get(g["kind"], 0) + 1
    return {
        "source": {"id": record.public_id, "label": lists.labels.label(record.public_id)},
        "total": len(rows),
        "page": page,
        "page_size": size,
        "pages": max(1, -(-len(rows) // size)),
        "by_kind": [
            {"kind": k, "label": r.KINDS[k].label if k in r.KINDS else k, "records": n}
            for k, n in sorted(kinds.items())
        ],
        "rows": shown,
    }
