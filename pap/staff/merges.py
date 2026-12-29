"""Person merges: two person records found to be one real person (rule 3).

    GET  /staff/v1/merge-queue                      open items from the loaders
    POST /staff/v1/merge-queue/{uuid}/resolve       {resolution, person_id}
    GET  /staff/v1/merges?person={id}
    POST /staff/v1/merges                           {from_person_id, into_person_id, reason}
    POST /staff/v1/merges/{uuid}/reverse            {reason}

A merge is an editor's decision, logged in merge_log (append-only) with its reason and, when
given, a document. Nothing is rewritten: the merged person's identity rows, claims and IDs
stay as they were and stay resolvable for history. person_redirect, the lookup that sends the
merged ID to the person kept, is rebuilt from merge_log after every merge or reversal, so a
reversal is one more log row. The merged person's page goes; their office terms show the
person kept.

A merge is refused when it would make one person stand twice in one contest or hold one
post twice at the same time (a day's overlap between one term and the next is a handover),
when either person is withdrawn or already merged, and when it would point a person at
themselves.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pap.staff.edits import EditError, bad, parse_request

if TYPE_CHECKING:
    from pap.staff.edits import Editor

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
RESOLUTIONS = ("match_existing", "mint_new", "reject")
MAX_LISTED = 200


def _request(body: Any, allowed: set[str]) -> tuple[dict[str, Any], Any]:
    if not isinstance(body, dict):
        raise bad("send a JSON object")
    meta = {"reason", "source"}
    unknown = sorted(set(body) - allowed - meta)
    if unknown:
        raise bad(f"unknown keys: {', '.join(unknown)}", {"allowed": sorted(allowed | meta)})
    return body, parse_request({k: v for k, v in body.items() if k in meta}, meta)


def _person(editor: Editor, ref: Any, what: str) -> tuple[UUID, str, str]:
    """(entity id, public id, state) of a person, as named: a merged ID is not followed."""
    if not isinstance(ref, str) or not ref:
        raise bad(f"`{what}` is the ID of a person")
    column = "id::text" if _UUID.fullmatch(ref) else "public_id"
    row = editor.ledger.fetchone(
        f"SELECT id, public_id, entity_type_code, state_code FROM entity WHERE {column} = %s",  # noqa: S608 - one of two literals
        (ref,),
    )
    if row is None:
        raise EditError(404, "not_found", f"No record has the ID {ref!r}.")
    if row[2] != "person":
        raise bad(f"{row[1]!r} is a {row[2]}, not a person")
    editor.allow(row[3])  # a merge writes on both people: both must be in scope
    return UUID(str(row[0])), row[1], row[3]


def _merged_into(editor: Editor, person: UUID) -> str | None:
    row = editor.ledger.fetchone(
        "SELECT e.public_id FROM person_redirect r JOIN entity e ON e.id = r.target_person_id "
        "WHERE r.retired_person_id = %s",
        (person,),
    )
    return str(row[0]) if row else None


def _family(editor: Editor, person: UUID) -> list[UUID]:
    """The person and everyone merged into them."""
    editor.ledger.cursor.execute(
        "SELECT retired_person_id FROM person_redirect WHERE target_person_id = %s", (person,)
    )
    return [person, *(UUID(str(row[0])) for row in editor.ledger.cursor.fetchall())]


def _clashes(editor: Editor, first: list[UUID], second: list[UUID]) -> list[str]:
    """What the two would hold twice as one person: a contest, or one post at one time. One
    term following another may overlap it by a day, as it does for a re-elected member."""
    problems = []
    editor.ledger.cursor.execute(
        "SELECT e.public_id, a.id, b.id FROM candidacy a JOIN candidacy b "
        "ON b.contest_id = a.contest_id JOIN entity e ON e.id = a.contest_id "
        "WHERE a.person_id = ANY(%s) AND b.person_id = ANY(%s) ORDER BY 1",
        (first, second),
    )
    stood = [(pid, UUID(str(a)), UUID(str(b))) for pid, a, b in editor.ledger.cursor.fetchall()]
    withdrawn = editor.withdrawn_among(sorted({x for _, a, b in stood for x in (a, b)}))
    both = {pid for pid, a, b in stood if a not in withdrawn and b not in withdrawn}
    problems += [f"both stood in {pid}" for pid in sorted(both)]
    editor.ledger.cursor.execute(
        "SELECT DISTINCT a.public_id, b.public_id FROM office_term ta "
        "JOIN office_term tb ON tb.post_id = ta.post_id "
        "JOIN office_term_current a ON a.entity_id = ta.id "
        "JOIN office_term_current b ON b.entity_id = tb.id "
        "CROSS JOIN LATERAL (SELECT coalesce(a.start_on, '-infinity'::date) AS a_start, "
        " coalesce(a.end_on, 'infinity'::date) AS a_end, "
        " coalesce(b.start_on, '-infinity'::date) AS b_start, "
        " coalesce(b.end_on, 'infinity'::date) AS b_end) d "
        "WHERE ta.person_id = ANY(%s) AND tb.person_id = ANY(%s) "
        "AND a_start < b_end AND b_start < a_end "
        # A re-elected member: the outgoing House ends a day after the new one is constituted.
        "AND NOT (a_start < b_start AND a_end < b_end AND a_end <= b_start + 1) "
        "AND NOT (b_start < a_start AND b_end < a_end AND b_end <= a_start + 1) "
        "ORDER BY 1, 2",
        (first, second),
    )
    problems += [
        f"both held one post at the same time ({a} and {b})"
        for a, b in editor.ledger.cursor.fetchall()
    ]
    return problems


def rebuild_redirects(editor: Editor) -> None:
    """person_redirect from merge_log: every merge not reversed, followed to the person kept
    at the end of the chain."""
    cursor = editor.ledger.cursor
    cursor.execute(
        "SELECT m.id, m.from_person_id, m.into_person_id FROM merge_log m "
        "WHERE m.action_code = 'merge' AND NOT EXISTS (SELECT 1 FROM merge_log r "
        "WHERE r.reverses_merge_id = m.id) ORDER BY m.created_at, m.id"
    )
    active = {UUID(str(f)): (UUID(str(m)), UUID(str(i))) for m, f, i in cursor.fetchall()}
    cursor.execute("DELETE FROM person_redirect")
    for retired, (merge_id, into) in active.items():
        target, seen = into, {retired}
        while target in active and target not in seen:
            seen.add(target)
            target = active[target][1]
        if target in seen:  # never written: a merge into a merged person is refused
            raise EditError(409, "cycle", "These merges would point a person at themselves.")
        cursor.execute(
            "INSERT INTO person_redirect (retired_person_id, target_person_id, merge_log_id) "
            "VALUES (%s, %s, %s)",
            (retired, target, merge_id),
        )


def _refresh(editor: Editor, people: list[UUID]) -> None:
    """Rebuild the pages of these people and of their office terms."""
    editor.ledger.cursor.execute(
        "SELECT id FROM office_term WHERE person_id = ANY(%s) ORDER BY id", (people,)
    )
    terms = [UUID(str(row[0])) for row in editor.ledger.cursor.fetchall()]
    for entity_id in (*people, *terms):
        editor.projector.rebuild(entity_id)


def merge(editor: Editor, body: Any, queue_item: UUID | None = None) -> dict[str, Any]:
    given, request = _request(body, {"from_person_id", "into_person_id"})
    old = _person(editor, given.get("from_person_id"), "from_person_id")
    kept = _person(editor, given.get("into_person_id"), "into_person_id")
    if old[0] == kept[0]:
        raise bad("a person cannot be merged into themselves")
    for person, what in ((old, "from_person_id"), (kept, "into_person_id")):
        target = _merged_into(editor, person[0])
        if target:
            raise EditError(
                409,
                "already_merged",
                f"{person[1]!r} is already merged into {target!r}; use that person.",
                {"field": what, "merged_into": target},
            )
    hidden = editor.withdrawn_among([old[0], kept[0]])
    if hidden:
        raise EditError(409, "withdrawn", "A withdrawn person cannot be merged; restore first.")
    problems = _clashes(editor, _family(editor, old[0]), _family(editor, kept[0]))
    if problems:
        raise EditError(
            409,
            "would_clash",
            "These two cannot be one person: " + "; ".join(problems[:5]) + ".",
            {"clashes": problems},
        )
    source = editor.source(old[2], request.source) if request.source else None
    found = editor.ledger.fetch_required(
        "INSERT INTO merge_log (action_code, from_person_id, into_person_id, "
        "merge_queue_item_id, source_record_id, reason) "
        "VALUES ('merge', %s, %s, %s, %s, %s) RETURNING id",
        (
            old[0],
            kept[0],
            queue_item,
            source.id if source else None,
            json.dumps(request.reason, ensure_ascii=False),
        ),
    )
    moved = _family(editor, old[0])
    rebuild_redirects(editor)
    _refresh(editor, [*moved, kept[0]])
    return {"merge_id": str(found[0]), "from": old[1], "into": kept[1], "merged": True}


def reverse(editor: Editor, merge_id: str, body: Any) -> dict[str, Any]:
    _, request = _request(body, set())
    if not _UUID.fullmatch(merge_id):
        raise EditError(404, "not_found", f"No merge has the ID {merge_id!r}.")
    row = editor.ledger.fetchone(
        "SELECT m.action_code, m.from_person_id, m.into_person_id, "
        "EXISTS (SELECT 1 FROM merge_log r WHERE r.reverses_merge_id = m.id) "
        "FROM merge_log m WHERE m.id = %s FOR UPDATE",
        (merge_id,),
    )
    if row is None or row[0] != "merge":
        raise EditError(404, "not_found", f"No merge has the ID {merge_id!r}.")
    if row[3]:
        raise EditError(409, "already_reversed", "This merge is reversed already.")
    old, kept = UUID(str(row[1])), UUID(str(row[2]))
    editor.ledger.cursor.execute(
        "SELECT state_code FROM entity WHERE id = ANY(%s)", ([str(old), str(kept)],)
    )
    for (state,) in editor.ledger.cursor.fetchall():
        editor.allow(state)
    moved = _family(editor, old)
    editor.ledger.cursor.execute(
        "INSERT INTO merge_log (action_code, from_person_id, into_person_id, reverses_merge_id, "
        "reason) VALUES ('reverse', %s, %s, %s, %s)",
        (old, kept, merge_id, json.dumps(request.reason, ensure_ascii=False)),
    )
    rebuild_redirects(editor)
    _refresh(editor, [*moved, kept])
    names = editor.ledger.fetch_required(
        "SELECT (SELECT public_id FROM entity WHERE id = %s), "
        "(SELECT public_id FROM entity WHERE id = %s)",
        (old, kept),
    )
    return {"merge_id": merge_id, "from": names[0], "into": names[1], "reversed": True}


def merges(editor: Editor, person_ref: str | None) -> dict[str, Any]:
    person = _person(editor, person_ref, "person") if person_ref else None
    editor.ledger.cursor.execute(
        "SELECT m.id, m.action_code, f.public_id, i.public_id, m.reverses_merge_id, m.reason, "
        "m.created_at FROM merge_log m JOIN entity f ON f.id = m.from_person_id "
        "JOIN entity i ON i.id = m.into_person_id "
        "WHERE %s::uuid IS NULL OR %s IN (m.from_person_id, m.into_person_id) "
        "ORDER BY m.created_at DESC, m.id DESC LIMIT %s",
        (person[0] if person else None, person[0] if person else None, MAX_LISTED),
    )
    return {
        "merges": [
            {
                "id": str(mid),
                "action": action,
                "from": old,
                "into": kept,
                "reverses": str(rev) if rev else None,
                "reason": json.loads(reason) if isinstance(reason, str) else reason,
                "at": at.isoformat(),
            }
            for mid, action, old, kept, rev, reason, at in editor.ledger.cursor.fetchall()
        ]
    }


# ---------------------------------------------------------------- the loaders' queue


def queue(editor: Editor) -> dict[str, Any]:
    editor.ledger.cursor.execute(
        "SELECT q.id, q.candidate_person_ids, q.match_signal_codes, q.created_at "
        "FROM merge_queue_item q WHERE q.workflow_state_code = 'open' "
        "ORDER BY q.created_at, q.id LIMIT %s",
        (MAX_LISTED,),
    )
    items = editor.ledger.cursor.fetchall()
    out = []
    for qid, people, signals, at in items:
        editor.ledger.cursor.execute(
            "SELECT e.id, e.public_id, pc.name ->> 'en' FROM entity e "
            "LEFT JOIN person_current pc ON pc.entity_id = e.id WHERE e.id = ANY(%s)",
            (list(people),),
        )
        named = {UUID(str(i)): (pid, name) for i, pid, name in editor.ledger.cursor.fetchall()}
        out.append(
            {
                "id": str(qid),
                # The first is the person the loader added; the rest were already recorded.
                "people": [
                    {"id": named[UUID(str(p))][0], "name": named[UUID(str(p))][1]}
                    for p in people
                    if UUID(str(p)) in named
                ],
                "signals": list(signals),
                "queued_at": at.isoformat(),
            }
        )
    return {"items": out}


def resolve(editor: Editor, item_id: str, body: Any) -> dict[str, Any]:
    """Decide a queued match: the person the loader added is the same as an earlier one
    (match_existing: merged into it), a different person (mint_new: kept apart), or the
    item was wrong (reject)."""
    given, _ = _request(body, {"resolution", "person_id"})
    if not _UUID.fullmatch(item_id):
        raise EditError(404, "not_found", f"No queue item has the ID {item_id!r}.")
    row = editor.ledger.fetchone(
        "SELECT candidate_person_ids, workflow_state_code FROM merge_queue_item "
        "WHERE id = %s FOR UPDATE",
        (item_id,),
    )
    if row is None:
        raise EditError(404, "not_found", f"No queue item has the ID {item_id!r}.")
    if row[1] != "open":
        raise EditError(409, "resolved", "This queue item is resolved already.")
    resolution = given.get("resolution")
    if resolution not in RESOLUTIONS:
        raise bad(f"`resolution` is one of: {', '.join(RESOLUTIONS)}")
    people = [UUID(str(p)) for p in row[0]]
    for person in people:  # every decision is about all of them, keeping them apart too
        editor.allow_record(person)
    added = people[0]
    result: dict[str, Any] = {"id": item_id, "resolution": resolution}
    resolved_person = added
    if resolution == "match_existing":
        kept = _person(editor, given.get("person_id"), "person_id")
        if kept[0] not in people[1:]:
            raise bad("`person_id` is one of the people the item suggests")
        added_id = editor.ledger.fetch_required(
            "SELECT public_id FROM entity WHERE id = %s", (added,)
        )[0]
        body_for_merge = {
            "from_person_id": added_id,
            "into_person_id": kept[1],
            **{k: given[k] for k in ("reason", "source") if given.get(k)},
        }
        result["merge"] = merge(editor, body_for_merge, queue_item=UUID(item_id))
        resolved_person = kept[0]
    elif given.get("person_id"):
        raise bad("only match_existing names a person")
    editor.ledger.cursor.execute(
        "UPDATE merge_queue_item SET workflow_state_code = 'resolved', resolved_at = now(), "
        "resolved_by_user_id = pap_current_user_id(), resolution_code = %s, "
        "resolved_person_id = %s WHERE id = %s",
        (resolution, None if resolution == "reject" else resolved_person, item_id),
    )
    return result
