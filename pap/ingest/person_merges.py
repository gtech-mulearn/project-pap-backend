"""Reviewed decisions on people recorded twice (reference/<state>_person_merges.json).

The loaders keep a candidate of two elections as two people, because a results sheet carries no
father's name. An editor merges them, but a merge lives only in the database: one built again
from the sheet has none. The decisions are therefore kept in the repository and `apply` makes
the ones a database does not have yet.

A person has a new ID in every new database, so each is named by a contest they stood in and an
English name on record there. A merge that an editor reversed is not made again. Everything goes
through the staff merge service, with its checks and its log.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db import connections, transaction

from pap.ingest.constants import REFERENCE_DIR


@dataclass
class Applied:
    merged: list[str] = field(default_factory=list)
    kept_apart: list[str] = field(default_factory=list)
    already: int = 0
    not_loaded: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def decisions(state: str = "kl") -> dict[str, Any] | None:
    path = REFERENCE_DIR / f"{state}_person_merges.json"
    if not path.exists():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def apply(using: str, state: str = "kl", *, check: bool = False) -> Applied:
    """Make the missing decisions in one transaction. `check` rolls everything back."""
    # The staff app imports pap.ingest, so it is imported when it is needed.
    from pap.staff.edits import EditError, Editor

    result = Applied()
    data = decisions(state)
    if data is None:
        return result
    connection = connections[using]
    with transaction.atomic(using=using), connection.cursor() as cursor:
        editor = Editor(cursor, connection.connection)
        work: list[tuple[Any, dict[str, str], dict[str, Any]]] = [
            (_merge, old, row) for row in data["same_person"] for old in row["merge"]
        ]
        work += [(_keep_apart, row["people"][0], row) for row in data["different_people"]]
        for act, person, row in work:
            try:
                with transaction.atomic(using=using):
                    act(editor, person, row, result)
            except EditError as exc:
                result.problems.append(f"{label(person)}: {exc.message}")
        if check:
            transaction.set_rollback(True, using=using)
    return result


def label(person: dict[str, str]) -> str:
    return f"{person['name']} ({person['contest'].removeprefix('pap-contest:')})"


def _letters(name: str | None) -> str:
    return "".join(ch for ch in (name or "").casefold() if ch.isalnum())


def _find(editor: Any, person: dict[str, str], result: Applied) -> tuple[UUID, str] | None:
    """(entity id, public id) of the one candidate of the contest with this name."""
    editor.ledger.cursor.execute(
        "SELECT DISTINCT p.id, p.public_id, c.value #>> '{}' FROM candidacy cd "
        "JOIN entity ct ON ct.id = cd.contest_id JOIN entity p ON p.id = cd.person_id "
        "JOIN claim c ON c.entity_id = p.id AND c.state_code = p.state_code "
        "AND c.field_key = 'name.en' WHERE ct.public_id = %s",
        (person["contest"],),
    )
    wanted = _letters(person["name"])
    found = {
        (UUID(str(i)), str(pid))
        for i, pid, name in editor.ledger.cursor.fetchall()
        if _letters(name) == wanted
    }
    if len(found) == 1:
        return found.pop()
    if found:
        result.problems.append(f"{label(person)}: {len(found)} candidates have this name")
    else:
        result.not_loaded.append(label(person))
    return None


def _queued(editor: Any, first: UUID, second: UUID) -> tuple[str, UUID] | None:
    """The open queue item about these two, and the person the loader added in it."""
    row = editor.ledger.fetchone(
        "SELECT id, candidate_person_ids[1] FROM merge_queue_item "
        "WHERE workflow_state_code = 'open' AND candidate_person_ids @> %s::uuid[] "
        "ORDER BY created_at, id LIMIT 1",
        ([str(first), str(second)],),
    )
    return (str(row[0]), UUID(str(row[1]))) if row else None


def _merge(editor: Any, old: dict[str, str], row: dict[str, Any], result: Applied) -> None:
    from pap.staff import merges

    retired, kept = _find(editor, old, result), _find(editor, row["keep"], result)
    if retired is None or kept is None:
        return
    decided = editor.ledger.fetchone(
        "SELECT 1 FROM merge_log WHERE action_code = 'merge' AND from_person_id = %s "
        "AND into_person_id = %s",
        (retired[0], kept[0]),
    )
    if decided:  # made before; if an editor reversed it since, that stands
        result.already += 1
        return
    item = _queued(editor, retired[0], kept[0])
    if item and item[1] == retired[0]:
        body = {"resolution": "match_existing", "person_id": kept[1], "reason": row["reason"]}
        merges.resolve(editor, item[0], body)
    else:
        body = {"from_person_id": retired[1], "into_person_id": kept[1], "reason": row["reason"]}
        merges.merge(editor, body)
    result.merged.append(f"{label(old)} into {label(row['keep'])}")


def _keep_apart(editor: Any, _: dict[str, str], row: dict[str, Any], result: Applied) -> None:
    from pap.staff import merges

    first, second = (_find(editor, person, result) for person in row["people"])
    if first is None or second is None:
        return
    item = _queued(editor, first[0], second[0])
    if item is None:
        result.already += 1
        return
    merges.resolve(editor, item[0], {"resolution": "mint_new", "reason": row["reason"]})
    result.kept_apart.append(" and ".join(label(person) for person in row["people"]))
