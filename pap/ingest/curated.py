"""Sourced facts that no collection sheet carries (reference/<state>_curated_facts.json): the
state's name (issue #62), its districts (issue #75) and the heads and deputies of local bodies
(issue #61).

They were first typed straight into the dev database and were lost when it was built again, so
they are kept in the repository. `apply` adds only what is missing and never changes a value:
a post that already has a holder, or a name that already has a claim, is left as it is, so an
editor's later correction or withdrawal survives. Everything is written through the staff edit
service, with its checks, and shows "?" until a checker verifies it.

A person has a new ID in every new database, so a head is found by the ward they were elected
from, and only if the name on record there (now or before a correction) is the expected one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from django.db import connections, transaction

from pap.ingest import ids
from pap.ingest.constants import REFERENCE_DIR

WARD_ROLES = ("ward_member", "councillor")


@dataclass
class Applied:
    added: list[str] = field(default_factory=list)
    already: int = 0
    not_loaded: int = 0  # the local body is not in this database
    problems: list[str] = field(default_factory=list)


def facts(state: str = "kl") -> dict[str, Any] | None:
    path = REFERENCE_DIR / f"{state}_curated_facts.json"
    if not path.exists():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def apply(
    using: str, state: str = "kl", *, check: bool = False, only_districts: bool = False
) -> Applied:
    """Add the missing facts in one transaction. `check` rolls everything back.

    An upload adds the districts first (`only_districts`), because the sheet names the
    district of each seat and local body and links only to one that is already there."""
    # The staff app imports pap.ingest, so it is imported when it is needed.
    from pap.staff.edits import EditError, Editor

    result = Applied()
    data = facts(state)
    if data is None:
        return result
    connection = connections[using]
    with transaction.atomic(using=using), connection.cursor() as cursor:
        editor = Editor(cursor, connection.connection, "importer")
        work = [(_district, row) for row in data["districts"]]
        if not only_districts:
            work += [(_state_name, row) for row in data["state_names"]]
            work += [(_head, row) for row in data["local_body_heads"]]
        for add, row in work:
            try:
                with transaction.atomic(using=using):
                    add(editor, data, row, result)
            except EditError as exc:
                what = row.get("id") or row.get("name_en") or f"{row['local_body']} {row['role']}"
                result.problems.append(f"{what}: {exc.message} {exc.details or ''}".rstrip())
        if check:
            transaction.set_rollback(True, using=using)
    return result


def district_counts(using: str, state: str = "kl") -> list[tuple[str, int, int]]:
    """What a rebuilt database must show (issue #75): (what, how many are there, how many
    there should be) for the districts and for the places that name their district."""
    data = facts(state)
    with connections[using].cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FILTER (WHERE place_type_code = 'district'), "
            "count(*) FILTER (WHERE place_type_code = 'local_body' AND district_ids IS NOT NULL), "
            "count(*) FILTER (WHERE place_type_code = 'local_body'), "
            "count(*) FILTER (WHERE seat_type_code IN ('ac', 'pc') AND district_ids IS NOT NULL), "
            "count(*) FILTER (WHERE seat_type_code IN ('ac', 'pc')) "
            "FROM place_current WHERE state_code = %s",
            (state,),
        )
        districts, bodies, all_bodies, seats, all_seats = cursor.fetchone()
    return [
        ("districts", districts, len(data["districts"]) if data else districts),
        ("local bodies that name their district", bodies, all_bodies),
        ("seats that name their district", seats, all_seats),
    ]


def _state_name(editor: Any, data: dict[str, Any], row: dict[str, Any], result: Applied) -> None:
    record = editor.find(row["id"])
    if row["field"] in editor.claims(record):
        result.already += 1
        return
    body = {
        "reason": row["reason"],
        "values": {row["field"]: row["value"]},
        "source": row["source"],
    }
    if row.get("valid_from"):
        body["valid_from"] = row["valid_from"]
    editor.lock(record)
    editor.patch(record, body)
    result.added.append(f"{row['id']} {row['field']} = {row['value']}")


def _district(editor: Any, data: dict[str, Any], row: dict[str, Any], result: Applied) -> None:
    from pap.staff import registry

    public_id = ids.district(data["state"], row["lgd_code"])
    # Registered counts, shown or not: a district an editor withdrew stays withdrawn.
    if editor.ledger.fetchone("SELECT 1 FROM entity WHERE public_id = %s", (public_id,)):
        result.already += 1
        return
    values = {
        "lgd_code": row["lgd_code"],
        "name.en": row["name_en"],
        "name.ml": row["name_ml"],
    }
    editor.create(
        registry.KINDS["district"],
        {
            "state": data["state"],
            "values": values,
            "source": row["source"],
            "reason": data["districts_reason"],
        },
    )
    result.added.append(f"{public_id} {row['name_en']}")


def _head(editor: Any, data: dict[str, Any], row: dict[str, Any], result: Applied) -> None:
    from pap.staff import registry

    place = f"{ids.state(data['state'])}/{row['local_body']}"
    house = ids.legislature_term(place, "local_council", row["term"])
    fetchone = editor.ledger.fetchone
    if fetchone("SELECT 1 FROM entity WHERE public_id = %s", (place,)) is None:
        result.not_loaded += 1
        return
    post = ids.post(place, row["role"])
    held = fetchone(
        "SELECT 1 FROM office_term t JOIN entity p ON p.id = t.post_id WHERE p.public_id = %s",
        (post,),
    )
    if held is not None:
        result.already += 1
        return
    person = _ward_member(editor, data, row, place)
    if person is None:
        result.problems.append(
            f"{row['local_body']} {row['role']}: {row['name']} is not the member on record for "
            f"ward {row['ward']}; not added"
        )
        return
    common = {"reason": data["heads_reason"]}
    if fetchone("SELECT 1 FROM entity WHERE public_id = %s", (post,)) is None:
        values = {"place_id": place, "role_code": row["role"]}
        editor.create(registry.KINDS["post"], {**common, "values": values, "source": row["source"]})
    values = {
        "post_id": post,
        "person_id": person,
        "start_kind_code": "elected",
        "term_key": row.get("term_key") or row["term"],
    }
    if fetchone("SELECT 1 FROM entity WHERE public_id = %s", (house,)) is not None:
        values["legislature_term_id"] = house
    term = editor.create(
        registry.KINDS["office_term"], {**common, "values": values, "source": row["source"]}
    )
    for key, column in (("party", "party_id"), ("start_on", "start_on")):
        if key in row:
            record = editor.find(term["id"])
            body = {"values": {column: row[key]["value"]}, "source": row[key]["source"]}
            editor.patch(record, {**common, **body})
    result.added.append(f"{row['local_body']} {row['role']}: {row['name']}")


def _ward_member(editor: Any, data: dict[str, Any], row: dict[str, Any], place: str) -> str | None:
    ward = f"{place}/delimitation:{data['delimitation_year']}/ward:{row['ward']}"
    terms = [f"{ids.post(ward, role)}@{row['term']}" for role in WARD_ROLES]
    editor.ledger.cursor.execute(
        "SELECT DISTINCT p.public_id, c.value #>> '{}' FROM office_term t "
        "JOIN entity e ON e.id = t.id JOIN entity p ON p.id = t.person_id "
        "JOIN claim c ON c.entity_id = p.id AND c.state_code = p.state_code "
        "AND c.field_key = 'name.en' WHERE e.public_id = ANY(%s)",
        ([term.replace("pap-post:", "pap-term:", 1) for term in terms],),
    )
    wanted = _letters(row["name"])
    found = {pid for pid, name in editor.ledger.cursor.fetchall() if _letters(name) == wanted}
    return found.pop() if len(found) == 1 else None


def _letters(name: str | None) -> str:
    return "".join(ch for ch in (name or "").casefold() if ch.isalnum())
