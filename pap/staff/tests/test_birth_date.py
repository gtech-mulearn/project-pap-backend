"""The date of birth of an MP or MLA: entered in the person's edit form or on the Affidavits
tab, only from that person's own affidavit, and never public (owner decision, 31 Dec 2026)."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.ledger import verify_chain
from pap.ingest.tests import collection_factory as factory
from pap.staff.tests.test_affidavits import AFFIDAVIT_DOC, NEWS, edit, one
from pap.staff.tests.test_edits import ON, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

BORN = "1979-08-17"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def person(name: str = "Test Candidate One") -> str:
    return one("SELECT public_id FROM person_current WHERE name ->> 'en' = %s", (name,))


def own_affidavit() -> dict[str, str]:
    return {
        "id": one(
            "SELECT s.hash12 FROM affidavit_current a "
            "JOIN source_current s ON s.entity_id = a.source_record_id LIMIT 1"
        )
    }


def claims() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.value #>> '{}', c.publishable, r.record_type_code FROM claim c "
            "JOIN source_record r ON r.id = c.source_record_id "
            "WHERE c.field_key = 'birth_date' ORDER BY c.chain_seq"
        )
        return list(cursor.fetchall())


def assert_not_public(client: Client, public_id: str) -> None:
    for path in (
        f"people/{public_id}",
        "changes?order=newest&limit=100",
        f"changes?id={public_id}",
    ):
        body = pages.get(client, path)
        assert BORN not in str(body) and "birth_date" not in str(body), path


@override_settings(**ON)
def test_entered_in_the_edit_form_with_the_affidavit(client: Client, loaded: None) -> None:
    who = person()
    saved = edit(client, who, {"birth_date": BORN}, source=own_affidavit())
    assert saved.status_code == 200, saved.content
    assert claims() == [(BORN, False, "affidavit_form_26")]
    fields = {f["key"]: f for f in client.get(url(who)).json()["data"]["fields"]}
    assert fields["birth_date"]["shown"]["value"] == BORN
    assert_not_public(client, who)
    cleared = edit(client, who, {"birth_date": None})
    assert cleared.status_code == 200, cleared.content
    assert [c[1] for c in claims()] == [False, False]
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
@pytest.mark.parametrize("source", [None, NEWS, AFFIDAVIT_DOC])
def test_needs_the_persons_own_affidavit(client: Client, loaded: None, source: Any) -> None:
    extra = {"source": source} if source else {}
    refused = edit(client, person(), {"birth_date": BORN}, **extra)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "needs_affidavit"
    assert claims() == []


@override_settings(**ON)
def test_only_an_mp_or_mla(client: Client, loaded: None) -> None:
    other = person("Test Candidate Two")
    refused = edit(client, other, {"birth_date": BORN}, source=own_affidavit())
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "not_mp_or_mla"


@override_settings(**ON)
@pytest.mark.parametrize("born", ["2020-01-01", "1850-01-01", "2999-01-01"])
def test_a_date_that_cannot_be_right(client: Client, loaded: None, born: str) -> None:
    refused = edit(client, person(), {"birth_date": born}, source=own_affidavit())
    assert refused.status_code == 422
    assert "birth_date" in refused.json()["error"]["details"]["fields"]


@override_settings(**ON)
def test_other_fields_need_no_affidavit(client: Client, loaded: None) -> None:
    assert edit(client, person(), {"honorific": "Dr."}).status_code == 200


# ---------------------------------------------------------------- the sheet


def load(path: Path, born: date | None, **changes: Any) -> str:
    data = factory.rows()
    data["Affidavits"][0] |= {"birth_date": born, **changes}
    out = io.StringIO()
    call_command("load_collection", str(factory.write(path, data)), stdout=out)
    return out.getvalue()


def test_read_from_the_affidavits_tab(tmp_path: Path) -> None:
    file = tmp_path / "sheet.xlsx"
    load(file, date.fromisoformat(BORN))
    assert claims() == [(BORN, False, "affidavit_form_26")]
    load(file, date.fromisoformat(BORN))  # a second load adds nothing
    assert len(claims()) == 1
    raw = one("SELECT count(*) FROM import_row WHERE mapped_values::text LIKE %s", (f"%{BORN}%",))
    assert raw == "0"


def test_left_out_of_the_sheet_with_a_warning(tmp_path: Path) -> None:
    file = tmp_path / "sheet.xlsx"
    output = load(file, date(2020, 1, 1))
    assert "date of birth" in output and "2020-01-01" not in output
    output = load(
        file, date.fromisoformat(BORN), name_in_declaration="Test Candidate Two", age=None
    )
    assert "only for MPs and MLAs" in output
    assert claims() == []


def test_clearing_a_link_only_affidavit_does_not_publish_it(tmp_path: Path) -> None:
    data = factory.rows()
    data["Affidavits"][0]["birth_date"] = date.fromisoformat(BORN)
    source = next(r for r in data["Sources"] if r["row_ref"] == "SRC-0004")
    source["link_only"] = "Yes"
    out = io.StringIO()
    call_command("load_collection", str(factory.write(tmp_path / "s.xlsx", data)), stdout=out)
    hash12 = one(
        "SELECT s.hash12 FROM claim c JOIN source_current s ON s.entity_id = c.source_record_id "
        "WHERE c.field_key = 'birth_date'"
    )
    call_command("clear_sources", hash12, reason="test decision", stdout=out)
    assert claims() == [(BORN, False, "affidavit_form_26")]
