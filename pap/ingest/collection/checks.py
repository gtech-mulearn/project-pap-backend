"""The checks run before and after every upload, so a load never leaves duplicates.

Before: the file is checked (reader), the database is counted, and records that already
look duplicated are listed, so a later report can tell new problems from old ones.

After: the counts are compared (what this upload added), the same scan runs again and any
duplicate the upload introduced is reported, the ledger chain of every touched record is
re-verified, and the whole file is written a second time inside a savepoint that is then
rolled back: that second pass must add nothing. If it would, the upload is undone.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.backends.utils import CursorWrapper

from pap.ingest import text
from pap.ingest.constants import CHAIN_COLUMNS
from pap.ingest.ledger import chain_rows, check_chain
from pap.shared.constants import SHARED_POSTS

# Tables the loader writes outside the entity registry. The import_* audit tables are left
# out: they record each upload, so a second upload is meant to add to them.
ROW_TABLES = (
    "claim",
    "claim_event",  # verifications from ticked rows of the sheet
    "external_id",
    "source_record",
    "entity_image",
    "person_match_input",
    "merge_queue_item",
    "field_observation_source",
    "rti_request",
    "rti_reply",
    "coverage_entry",
)


@dataclass
class Snapshot:
    entities: dict[str, int] = field(default_factory=dict)
    rows: dict[str, int] = field(default_factory=dict)
    duplicates: set[str] = field(default_factory=set)


def counts(cursor: CursorWrapper, state: str) -> tuple[dict[str, int], dict[str, int]]:
    """Records per entity type, and rows per written table (ROW_TABLES), of this upload only.

    Every row carries now(), the time its transaction began, so what an editor saves while the
    upload runs is not counted as the file's (it would fail the second pass, which must add
    nothing, and undo a good upload)."""
    cursor.execute(
        "SELECT entity_type_code, count(*) FROM entity WHERE state_code IN (%s, 'in') "
        "AND created_at = now() GROUP BY entity_type_code",
        (state,),
    )
    entities = {str(kind): int(n) for kind, n in cursor.fetchall()}
    rows: dict[str, int] = {}
    for table in ROW_TABLES:
        # ROW_TABLES is a constant list of table names, no outside text.
        cursor.execute(f"SELECT count(*) FROM {table} WHERE created_at = now()")  # noqa: S608
        row = cursor.fetchone()
        rows[table] = int(row[0]) if row else 0
    return entities, rows


def snapshot(cursor: CursorWrapper, state: str) -> Snapshot:
    entities, rows = counts(cursor, state)
    return Snapshot(entities, rows, set(duplicate_scan(cursor, state)))


def added(before: Snapshot, after: Snapshot) -> dict[str, int]:
    """New records per type and new rows per table (never negative: nothing is deleted)."""
    return grown((before.entities, before.rows), (after.entities, after.rows))


def grown(
    before: tuple[dict[str, int], dict[str, int]], after: tuple[dict[str, int], dict[str, int]]
) -> dict[str, int]:
    found: dict[str, int] = {}
    for old, new, label in ((before[0], after[0], ""), (before[1], after[1], "rows in ")):
        for key in sorted(set(old) | set(new)):
            if new.get(key, 0) != old.get(key, 0):
                found[f"{label}{key}"] = new.get(key, 0) - old.get(key, 0)
    return found


def _rows(cursor: CursorWrapper, query: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
    cursor.execute(query, params)
    return [tuple(r) for r in cursor.fetchall()]


def duplicate_scan(cursor: CursorWrapper, state: str) -> list[str]:
    """Records that look like one real thing stored twice (rule 3: one record per thing)."""
    found: list[str] = []

    # People: the same name holding or contesting the same place, under two IDs. People the
    # loader kept apart on purpose and sent to the merge queue are an editor's to decide,
    # not duplicates.
    queued = [
        {str(p) for p in group}
        for (group,) in _rows(
            cursor,
            "SELECT candidate_person_ids FROM merge_queue_item WHERE workflow_state_code = 'open'",
            (),
        )
    ]
    people: dict[tuple[str, Any], dict[str, str]] = {}
    for name, place, entity_id, public_id in _rows(
        cursor,
        "SELECT p.name->>'en', x.place_id, p.entity_id, p.public_id FROM person_current p JOIN ("
        " SELECT cd.person_id, c.seat_id AS place_id FROM candidacy cd "
        " JOIN contest c ON c.id = cd.contest_id WHERE cd.state_code = %s"
        " UNION SELECT t.person_id, po.place_id FROM office_term t "
        " JOIN post po ON po.id = t.post_id WHERE t.state_code = %s"
        ") x ON x.person_id = p.entity_id WHERE p.state_code = %s",
        (state, state, state),
    ):
        key = (text.normalise_key(text.person_name(name or "")), place)
        people.setdefault(key, {})[str(entity_id)] = public_id
    for (name, _place), members in sorted(people.items(), key=lambda i: i[0][0]):
        if len(members) < 2 or not name:
            continue
        if any(set(members) <= q for q in queued):
            continue
        found.append(
            f"person {name!r} at one place under {len(members)} IDs: {sorted(members.values())}"
        )

    # Posts: one post held by two people over the same start date (a committee's members
    # share their post, so they are left out).
    for post, start, holders in _rows(
        cursor,
        "SELECT e.public_id, c.start_on, array_agg(DISTINCT c.person_id::text) "
        "FROM office_term_current c JOIN entity e ON e.id = c.post_id "
        "JOIN post p ON p.id = c.post_id "
        "WHERE c.state_code = %s AND c.start_on IS NOT NULL AND p.role_code <> ALL(%s) "
        "GROUP BY e.public_id, c.start_on HAVING count(DISTINCT c.person_id) > 1",
        (state, sorted(SHARED_POSTS)),
    ):
        found.append(f"post {post} has {len(holders)} holders starting {start}")

    # Places, parties, elections, schemes: the same name twice.
    for label, query, params in (
        (
            "place",
            "SELECT place_type_code, coalesce(seat_type_code, local_body_type_code, ''), "
            "coalesce(eci_number::text, ward_number::text, ''), name->>'en', public_id "
            "FROM place_current WHERE state_code = %s AND place_type_code <> 'ward'",
            (state,),
        ),
        (
            "party",
            "SELECT '', '', '', coalesce(short_name->>'en', name->>'en'), public_id "
            "FROM party_current WHERE state_code = 'in'",
            (),
        ),
        (
            "election",
            "SELECT election_type_code, election_year::text, '', name->>'en', public_id "
            "FROM election_current WHERE state_code IN (%s, 'in')",
            (state,),
        ),
        (
            "fund scheme",
            "SELECT '', '', '', name->>'en', public_id FROM fund_scheme_current "
            "WHERE state_code IN (%s, 'in')",
            (state,),
        ),
    ):
        groups: dict[tuple[Any, ...], set[str]] = {}
        for kind, sub, number, name, public_id in _rows(cursor, query, params):
            group = (kind, sub, number, text.normalise_key(name or ""))
            if group[3]:
                groups.setdefault(group, set()).add(public_id)
        for group, public_ids in sorted(groups.items()):
            if len(public_ids) > 1:
                found.append(
                    f"{label} {group[3]!r} under {len(public_ids)} IDs: {sorted(public_ids)}"
                )
    return found


def verify_touched(cursor: CursorWrapper, entity_ids: Iterable[UUID]) -> list[str]:
    """Recompute the hash chain of every claim on the records this upload touched."""
    touched = [str(e) for e in entity_ids]
    if not touched:
        return []
    # CHAIN_COLUMNS is a constant list of column names, no outside text.
    cursor.execute(
        f"SELECT {CHAIN_COLUMNS} FROM claim WHERE entity_id = ANY(%s::uuid[]) "  # noqa: S608
        "ORDER BY state_code, entity_id, field_key, chain_seq",
        (touched,),
    )
    return check_chain(chain_rows(cursor))
