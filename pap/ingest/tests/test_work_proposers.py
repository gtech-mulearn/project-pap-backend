"""Who recommended a work, when, and its category, from the sheet to the page (issue #109)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.db import connection

from pap.ingest.collection.constants import LATER_COLUMNS
from pap.ingest.ledger import verify_chain
from pap.ingest.tests import collection_factory as factory
from pap.ingest.tests.test_collection_reload_gaps import _load, _rows, _value
from pap.staff import merges
from pap.staff import registry as r
from pap.staff.edits import Editor

pytestmark = [pytest.mark.db, pytest.mark.django_db]

NAME = "Test Candidate One"  # the seat's member from 10 May 2031
IN_OFFICE = date(2031, 9, 1)
PROPOSER = (
    "SELECT p.name->>'en' FROM work_current w "
    "LEFT JOIN person_current p ON p.entity_id = w.proposed_by_person_id"
)
SOURCE = {
    "url": "https://example.org/members/earlier",
    "title": "Members of the earlier Test Assembly",
    "publisher": "Test Assembly",
    "record_type": "member_list",
}


def load(tmp_path: Path, drop: frozenset[str] = frozenset(), **work: Any) -> str:
    data = factory.rows()
    data["Works"][0].update(work)
    return _load(factory.write(tmp_path / "works.xlsx", data, drop=drop))


def member() -> str:
    """The public ID of the seat's member, whom the first load recorded."""
    return str(
        _value(
            "SELECT DISTINCT p.public_id FROM office_term_current t "
            "JOIN person_current p ON p.entity_id = t.person_id WHERE p.name->>'en' = %s",
            NAME,
        )
    )


def same_name_before() -> str:
    """The same name on record a second time, for the term that ended in May 2031."""
    post = _value(
        "SELECT e.public_id FROM post p JOIN entity e ON e.id = p.id WHERE role_code='mla'"
    )
    with connection.cursor() as cursor:
        editor = Editor(cursor, connection.connection)

        def add(kind: str, values: dict[str, Any]) -> str:
            body = {"values": values, "source": SOURCE, "reason": "Earlier term", "force_new": True}
            return str(editor.create(r.KINDS[kind], body)["id"])

        person = add("person", {"name.en": NAME, "name.ml": "ടെസ്റ്റ് ഒന്ന്"})
        add(
            "office_term",
            {
                "person_id": person,
                "post_id": post,
                "start_on": "2026-05-05",
                "end_on": "2031-05-09",
                "end_kind_code": "term_end",
            },
        )
    return person


def linked() -> str | None:
    found = _value(
        "SELECT p.public_id FROM work_current w "
        "JOIN person_current p ON p.entity_id = w.proposed_by_person_id"
    )
    return str(found) if found else None


def test_the_named_member_is_linked_with_the_date_and_category(tmp_path: Path) -> None:
    output = load(
        tmp_path,
        proposed_by=f"Shri {NAME.upper()}",
        recommended_on=IN_OFFICE,
        work_category="Repair and Renovation",
    )
    assert "office holder" not in output
    assert _value(PROPOSER) == NAME
    assert _value("SELECT category_code FROM work_current") == "repair_and_renovation"
    claims = dict(
        _rows(
            "SELECT c.field_key, c.value #>> '{}' FROM claim c "
            "JOIN work_current w ON w.entity_id = c.entity_id"
        )
    )
    assert claims["proposed_by_name"] == f"Shri {NAME.upper()}"  # as written
    assert claims["recommended_on"] == "2031-09-01"
    refs = _value("SELECT fact_refs FROM work_current")
    assert "proposed_by" in str(refs) and "category_code" in str(refs)
    assert verify_chain(connection.cursor()) == []


@pytest.mark.parametrize(
    ("work", "problem"),
    [
        ({"proposed_by": "Test Nobody"}, "no office holder called 'Test Nobody' is on record"),
        ({"proposed_by": "Test Candidate Two"}, "no office holder called 'Test Candidate Two'"),
        ({"proposed_by": NAME, "recommended_on": date(2020, 1, 1)}, "for that date"),
        ({"proposed_by": NAME, "sanction_fy": "2020-21"}, "for that year"),
    ],
    ids=["unknown name", "never held an office", "not in office that day", "nor that year"],
)
def test_a_name_that_fits_nobody_is_reported(
    tmp_path: Path, work: dict[str, Any], problem: str
) -> None:
    output = load(tmp_path, **{"sanction_fy": None, **work})
    assert problem in output and "not linked to a person" in output
    assert _value(PROPOSER) is None
    assert _value("SELECT count(*) FROM work_current") == 1  # the work itself loads


def test_the_date_tells_two_records_of_one_name_apart(tmp_path: Path) -> None:
    load(tmp_path)
    now, before = member(), same_name_before()
    output = load(tmp_path, proposed_by=NAME, sanction_fy=None)
    assert f"2 office holders are called '{NAME}'; not linked to a person" in output
    assert linked() is None
    load(tmp_path, proposed_by=NAME, recommended_on=date(2028, 1, 1))
    assert linked() == before
    load(tmp_path, proposed_by=NAME, recommended_on=IN_OFFICE)
    assert linked() == now


def test_a_merged_pair_is_one_person(tmp_path: Path) -> None:
    load(tmp_path)
    now, before = member(), same_name_before()
    with connection.cursor() as cursor:
        editor = Editor(cursor, connection.connection)
        merges.merge(
            editor, {"from_person_id": before, "into_person_id": now, "reason": "The same person"}
        )
    output = load(tmp_path, proposed_by=NAME, sanction_fy=None)
    assert "office holders are called" not in output
    assert linked() == now


def test_a_name_that_fits_nobody_leaves_the_link_and_says_so(tmp_path: Path) -> None:
    load(tmp_path, proposed_by=NAME, recommended_on=IN_OFFICE)
    output = load(tmp_path, proposed_by="Test Nobody", recommended_on=IN_OFFICE)
    assert "the person linked before stays" in output
    assert _value(PROPOSER) == NAME


def test_a_file_without_the_new_columns_loads_without_a_word(tmp_path: Path) -> None:
    load(tmp_path, proposed_by=NAME, recommended_on=IN_OFFICE, work_category="Normal/Others")
    output = load(tmp_path, drop=frozenset(key for _tab, key in LATER_COLUMNS))
    assert "recommended_on" not in output and "work_category" not in output
    assert _value(PROPOSER) == NAME  # and it takes nothing away
    assert _value("SELECT category_code FROM work_current") == "normal_others"
