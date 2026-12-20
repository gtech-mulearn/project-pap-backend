"""The console's global search box (note N40, A35): every kind of record, published or not,
by any of its words in English or Malayalam, a person's name typed any way ("vd sadishan"),
a public ID or a source's 12-character ID. Results carry readable labels, never only IDs."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from pap.api.search.constants import MIN_KEY_SIMILARITY, MIN_SIMILARITY
from pap.shared.constants import WITHDRAWN
from pap.staff import registry as r
from pap.staff.edits import Editor, bad
from pap.staff.lists import Lists
from pap.util import names

MIN_LENGTH = 2
MAX_RESULTS = 50
_HASH12 = re.compile(r"[0-9a-f]{12}")
_LATEST = (
    "NOT EXISTS (SELECT 1 FROM claim n WHERE n.state_code = c.state_code "
    "AND n.supersedes_claim_id = c.id)"
)

# Fields whose words are searched: names, titles and other short text of every kind.
TEXT_FIELDS = sorted(
    {f.key for kind in r.KINDS.values() for f in kind.fields if f.type in (r.TEXT, r.PLAIN)}
)


def search(editor: Editor, params: Any) -> dict[str, Any]:
    q = str(params.get("q") or "").strip()
    if len(q) < MIN_LENGTH:
        raise bad(f"`q` needs at least {MIN_LENGTH} characters")
    kind = params.get("kind") or None
    if kind is not None and r.kind_of(kind) is None:
        raise bad(f"no editable kind {kind!r}")
    try:
        limit = int(params.get("limit") or 20)
    except (TypeError, ValueError) as exc:
        raise bad("`limit` is a whole number") from exc
    if not 1 <= limit <= MAX_RESULTS:
        raise bad(f"`limit` is between 1 and {MAX_RESULTS}")
    cursor = editor.ledger.cursor
    scores: dict[UUID, tuple[float, str, str | None]] = {}

    def keep(entity_id: Any, score: float, field: str, text: str | None) -> None:
        eid = UUID(str(entity_id))
        if eid not in scores or score > scores[eid][0]:
            scores[eid] = (float(score), field, text)

    # 1. An ID typed or pasted: a public ID, an entity UUID or a source's short ID.
    cursor.execute(
        "SELECT e.id FROM entity e LEFT JOIN source_current s ON s.entity_id = e.id "
        "WHERE e.public_id = %s OR e.id::text = %s OR s.hash12 = %s",
        (q, q, q.lower() if _HASH12.fullmatch(q.lower()) else None),
    )
    for (entity_id,) in cursor.fetchall():
        keep(entity_id, 2.0, "id", None)

    # 2. Words in any name, title or text value shown now (any language).
    cursor.execute(
        "SELECT c.entity_id, c.field_key, c.value #>> '{}', "
        "greatest(similarity(c.value #>> '{}', %s), "
        "CASE WHEN (c.value #>> '{}') ILIKE %s THEN 1.0 ELSE 0 END) AS score "
        "FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE c.field_key = ANY(%s) AND " + _LATEST + " "
        "AND (%s::text IS NULL OR e.entity_type_code = %s) "
        "AND ((c.value #>> '{}') ILIKE %s OR similarity(c.value #>> '{}', %s) > %s) "
        "ORDER BY score DESC LIMIT 500",
        (q, f"%{_like(q)}%", TEXT_FIELDS, kind, kind, f"%{_like(q)}%", q, MIN_SIMILARITY),
    )
    for entity_id, field, text, score in cursor.fetchall():
        keep(entity_id, score, field, text)

    # 3. A person's name typed any way: folded keys compared word by word (pap/util/names.py).
    keys = names.query_keys(q)
    if keys and kind in (None, "person"):
        cursor.execute(
            "SELECT c.entity_id, c.value #>> '{}' FROM claim c JOIN entity e "  # noqa: S608 - constant SQL fragments only
            "ON e.id = c.entity_id WHERE e.entity_type_code = 'person' "
            "AND c.field_key = 'name.en' AND " + _LATEST,
        )
        people = [(eid, text) for eid, text in cursor.fetchall() if text]
        folded = [(eid, names.search_key(text)) for eid, text in people]
        folded = [(eid, key) for eid, key in folded if key]
        if folded:
            cursor.execute(
                "SELECT t.id, max(word_similarity(k.key, t.name)) FROM "
                "unnest(%s::uuid[], %s::text[]) AS t(id, name), unnest(%s::text[]) AS k(key) "
                "GROUP BY t.id HAVING max(word_similarity(k.key, t.name)) >= %s",
                (
                    [str(eid) for eid, _key in folded],
                    [key for _eid, key in folded],
                    keys,
                    MIN_KEY_SIMILARITY,
                ),
            )
            text_of = {UUID(str(eid)): text for eid, text in people}
            for entity_id, score in cursor.fetchall():
                keep(entity_id, score, "name.en", text_of.get(UUID(str(entity_id))))

    if not scores:
        return {"q": q, "total": 0, "results": [], "by_kind": []}
    cursor.execute(
        "SELECT e.id, e.public_id, e.entity_type_code, e.state_code, "
        "(SELECT c.value = 'true'::jsonb FROM claim c WHERE c.entity_id = e.id "
        "AND c.field_key = %s ORDER BY c.valid_from DESC, c.chain_seq DESC LIMIT 1) "
        "FROM entity e WHERE e.id = ANY(%s::uuid[]) "
        "AND (%s::text IS NULL OR e.entity_type_code = %s)",
        (WITHDRAWN, [str(i) for i in scores], kind, kind),
    )
    found = [
        (UUID(str(eid)), pid, code, state, bool(gone))
        for eid, pid, code, state, gone in cursor.fetchall()
        if code in r.KINDS
    ]
    # Best score first; on a tie, a match on the record's own name or title comes first
    # (a person before the affidavit that repeats their name).
    found.sort(key=lambda row: (-scores[row[0]][0], _own_name(scores[row[0]][1]), row[1]))
    by_kind: dict[str, int] = {}
    for _eid, _pid, code, _state, _gone in found:
        by_kind[code] = by_kind.get(code, 0) + 1
    shown = found[:limit]
    lists = Lists(editor)
    lists.labels.prepare({pid for _eid, pid, _code, _state, _gone in shown})
    results = []
    for eid, pid, code, state, gone in shown:
        score, field, text = scores[eid]
        kind_obj = r.KINDS[code]
        matched = kind_obj.field(field)
        results.append(
            {
                "id": pid,
                "kind": code,
                "kind_label": kind_obj.label,
                "label": lists.labels.label(pid) or kind_obj.label,
                "state": state,
                "withdrawn": gone,
                "matched": {
                    "field": field,
                    "label": "ID" if field == "id" else (matched.label if matched else field),
                    "text": text,
                },
                "score": round(min(score, 2.0), 3),
            }
        )
    return {
        "q": q,
        "total": len(found),
        "results": results,
        "by_kind": [
            {"kind": code, "label": r.KINDS[code].label, "count": n}
            for code, n in sorted(by_kind.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
    }


def _own_name(field: str) -> int:
    return 0 if field == "id" or field.split(".")[0] in ("name", "short_name", "title") else 1


def _like(text: str) -> str:
    """Text for ILIKE with its wildcards taken literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
