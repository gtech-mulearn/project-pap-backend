"""A by-election loads as its own election and its winner joins the sitting legislature term."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection

from pap.ingest.tests import factories

pytestmark = [pytest.mark.db, pytest.mark.django_db]

ELECTION = "pap-election:eci/kl/2022-05/ac-bye-83"
AC83 = "ocd-division/country:in/state:kl/delimitation:2008/ac:83"


def _one(query: str, *params: Any) -> tuple[Any, ...]:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
    assert row is not None
    return tuple(row)


def _count(table: str) -> int:
    return int(_one(f"SELECT count(*) FROM {table}")[0])  # noqa: S608 (fixed names)


@pytest.fixture
def loaded(tmp_path: Path) -> Path:
    first = factories.write(tmp_path / "officials.xlsx", factories.officials_rows())
    field = factories.write(tmp_path / "field.xlsx", factories.field_rows())
    call_command("load_workbook", str(first), str(field))
    bye = factories.write(tmp_path / "bye.xlsx", factories.bye_election_rows())
    call_command("load_workbook", str(bye))
    return bye


def test_election_and_contest_are_stored(loaded: Path) -> None:
    assert _one(
        "SELECT election_type_code, election_year, count_on::text FROM election_current "
        "WHERE public_id = %s",
        ELECTION,
    ) == ("ac_bye", 2022, "2022-06-03")
    assert (
        _one("SELECT count(*) FROM entity WHERE public_id LIKE %s", f"pap-contest:%{AC83}")[0] == 1
    )
    assert (
        _one(
            "SELECT count(*) FROM entity WHERE entity_type_code = 'candidacy' "
            "AND public_id LIKE %s",
            "pap-candidacy:eci/kl/2022-05/ac-bye-83#%",
        )[0]
        == 2  # the winner and the runner-up; NOTA is not a candidacy
    )


def test_winner_holds_the_seat_inside_the_15th_assembly_term(loaded: Path) -> None:
    row = _one(
        "SELECT lt.term_key, o.start_kind_code, o.end_on IS NULL "
        "FROM office_term_current o JOIN legislature_term lt ON lt.id = o.legislature_term_id "
        "WHERE o.public_id LIKE %s",
        f"pap-term:{AC83}#mla@2022",
    )
    assert row == ("2021", "by_election", True)
    # The by-election did not create a legislature term of its own.
    assert _one("SELECT count(*) FROM legislature_term WHERE term_key = '2022'")[0] == 0


def test_reload_adds_nothing(loaded: Path, tmp_path: Path) -> None:
    before = (_count("claim"), _count("entity"), _count("office_term_current"))
    again = factories.write(tmp_path / "again.xlsx", factories.bye_election_rows())
    call_command("load_workbook", str(again))
    assert (_count("claim"), _count("entity"), _count("office_term_current")) == before
