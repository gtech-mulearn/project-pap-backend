"""Person search: every typing style finds the person, and the result lists all current roles.

The synthetic officials workbook is loaded with its one MLA renamed to a name written with
initials and given the Chief Minister role text, so the person holds two offices at once.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client

from pap.ingest.ledger import Ledger
from pap.ingest.tests import factories
from pap.util import names

pytestmark = [pytest.mark.db, pytest.mark.django_db]

PORTFOLIO = "Chief Minister (Finance, Law and General Administration)"


def _rename(value: Any) -> Any:
    if isinstance(value, list):
        return [_rename(v) for v in value]
    if isinstance(value, str):
        return value.replace("Test Person One", "V. D. Satheesan").replace(
            "Shri Test Person One", "Shri V. D. Satheesan"
        )
    return value


def _officials() -> dict[str, list[list[Any]]]:
    sheets = {name: _rename(rows) for name, rows in factories.officials_rows().items()}
    sheets["Sheet1"][1][4] = PORTFOLIO
    return sheets


def _count(table: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 (fixed names)
        return int(cursor.fetchone()[0])


@pytest.fixture
def loaded(tmp_path: Path) -> None:
    officials = factories.write(tmp_path / "officials.xlsx", _officials())
    field = factories.write(tmp_path / "field.xlsx", factories.field_rows())
    call_command("load_workbook", str(officials), str(field))


def people(client: Client, q: str) -> list[dict[str, Any]]:
    response = client.get("/api/v1/search", {"q": q, "type": "person"})
    assert response.status_code == 200, response.content
    data: list[dict[str, Any]] = response.json()["data"]
    return data


@pytest.mark.parametrize(
    "typed",
    [
        "v d sadishan",
        "vd sadishan",
        "vdsatheesan",
        "v.d. satheesan",
        "V D SATHEESAN",
        "satheesan",
        "vd sat",
    ],
)
def test_every_typing_style_finds_the_person(loaded: None, client: Client, typed: str) -> None:
    found = people(client, typed)
    assert [r["name"]["en"] for r in found] == ["V. D. Satheesan"]


def test_unrelated_text_finds_nobody(loaded: None, client: Client) -> None:
    assert people(client, "vd xyzabc") == []


def test_result_lists_every_current_role(loaded: None, client: Client) -> None:
    (person,) = people(client, "vd sadishan")
    roles = {r["role"]: r for r in person["roles"]}
    assert set(roles) == {"chief_minister", "mla"}
    assert [r["role"] for r in person["roles"]] == ["chief_minister", "mla"]
    assert roles["chief_minister"]["place"]["type"] == "state"
    assert roles["mla"]["place"]["type"] == "assembly_constituency"
    assert roles["mla"]["place"]["number"] == 77
    assert roles["chief_minister"]["place"]["number"] is None
    assert roles["chief_minister"]["portfolio"]["en"] == PORTFOLIO


def test_other_kinds_carry_no_roles(loaded: None, client: Client) -> None:
    response = client.get("/api/v1/search", {"q": "Kalamassery"})
    rows = response.json()["data"]
    assert rows and all(r["roles"] is None for r in rows if r["type"] != "person")


def test_reload_adds_nothing(loaded: None, tmp_path: Path) -> None:
    before = (_count("claim"), _count("entity"), _count("post"), _count("office_term"))
    officials = factories.write(tmp_path / "again.xlsx", _officials())
    field = factories.write(tmp_path / "again_f.xlsx", factories.field_rows())
    call_command("load_workbook", str(officials), str(field))
    after = (_count("claim"), _count("entity"), _count("post"), _count("office_term"))
    assert after == before


def test_equal_matches_come_by_current_office_not_alphabet(loaded: None, client: Client) -> None:
    """Seven people called Satheesan: the one in a state office is not lost at the end."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for name in ("Indhira Satheesan", "K. B. Satheesan", "Rekha Satheesan"):
            public_id = f"pap-person:test-{name[0]}"
            entity_id = ledger.entity(public_id, "person", "kl")
            columns = {"name": {"en": name}, "search_key": names.search_key(name)}
            ledger.upsert_current("person_current", entity_id, public_id, "kl", columns, {})
    found = [r["name"]["en"] for r in people(client, "satheesan")]
    assert found == ["V. D. Satheesan", "Indhira Satheesan", "K. B. Satheesan", "Rekha Satheesan"]
    first = client.get("/api/v1/search?q=satheesan&type=person&limit=1")
    assert [r["name"]["en"] for r in first.json()["data"]] == ["V. D. Satheesan"]
