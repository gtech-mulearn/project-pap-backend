"""A local-language name can cite its own document, apart from the rest of its row: a party's
Malayalam name is printed in the Kerala Gazette, its English name in another list."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection

from pap.ingest.collection.constants import LATER_COLUMNS
from pap.ingest.tests import collection_factory as factory

PARTY = "pap-party:in/tpa"
BODY = "ocd-division/country:in/state:kl/mty:999001"
FRONT = "pap-front:in/tf"
ELECTION = "pap-election:eci/kl/2031-04/ac-general"
GAZETTE = f"{factory.URL}/gazette.pdf"
ELECTION_ML = "ടെസ്റ്റ് നിയമസഭാ തിരഞ്ഞെടുപ്പ് 2031"

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def load(path: Path, data: factory.Rows, **options: Any) -> str:
    out = io.StringIO()
    call_command("load_collection", str(factory.write(path, data, **options)), stdout=out)
    return out.getvalue()


def cited(public_id: str, field: str) -> list[tuple[Any, ...]]:
    """(value, link of the source, page) of every claim of one field, oldest first."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.value #>> '{}', s.original_url, c.source_locator ->> 'page', c.publishable "
            "FROM claim c JOIN entity e ON e.id = c.entity_id "
            "JOIN source_record s ON s.id = c.source_record_id "
            "WHERE e.public_id = %s AND c.field_key = %s ORDER BY c.chain_seq",
            (public_id, field),
        )
        return [tuple(r) for r in cursor.fetchall()]


def shown_name(table: str, public_id: str) -> dict[str, str]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT name::text FROM {table} WHERE public_id = %s",  # noqa: S608 - fixed names
            (public_id,),
        )
        row = cursor.fetchone()
    assert row is not None
    found: dict[str, str] = json.loads(row[0])
    return found


def with_gazette(*, link_only: str = "No") -> factory.Rows:
    data = factory.rows()
    data["Sources"].append(
        {**data["Sources"][0], "row_ref": "SRC-0009", "url": GAZETTE, "title": "Test Gazette"}
        | {"document_type": "gazette_notification", "link_only": link_only}
    )
    for tab in ("Parties", "Local bodies", "Elections"):
        data[tab][0] |= {"local_source_ref": "SRC-0009", "local_page": 306, "page": 7}
    data["Elections"][0]["name_local"] = ELECTION_ML
    return data


def test_a_local_name_is_credited_to_its_own_source_and_page(tmp_path: Path) -> None:
    output = load(tmp_path / "a.xlsx", with_gazette())
    assert "left out" not in "\n".join(x for x in output.splitlines() if "local" in x)
    for public_id in (PARTY, BODY, ELECTION):
        assert [r[1:] for r in cited(public_id, "name.ml")] == [(GAZETTE, "306", True)]
        (english,) = cited(public_id, "name.en")
        assert english[1] != GAZETTE
        assert english[2] == "7"
    assert shown_name("election_current", ELECTION)["ml"] == ELECTION_ML


def test_loading_the_same_file_again_adds_no_claim(tmp_path: Path) -> None:
    load(tmp_path / "a.xlsx", with_gazette())
    load(tmp_path / "b.xlsx", with_gazette())
    assert len(cited(PARTY, "name.ml")) == 1
    assert len(cited(ELECTION, "name.ml")) == 1


def test_a_link_only_source_of_the_name_is_respected(tmp_path: Path) -> None:
    load(tmp_path / "a.xlsx", with_gazette(link_only="Yes"))
    assert cited(PARTY, "name.ml")[0][3] is False
    assert cited(PARTY, "name.en")[0][3] is True
    # The public row shows the English name only.
    assert "ml" not in shown_name("party_current", PARTY)


def test_without_its_own_source_the_name_keeps_the_rows_source(tmp_path: Path) -> None:
    data = factory.rows()
    data["Parties"][0]["page"] = 7
    load(tmp_path / "a.xlsx", data)
    ((_, link, page, _),) = cited(PARTY, "name.ml")
    assert (link, page) == (f"{factory.URL}/members.pdf", "7")


def test_an_unknown_source_leaves_the_name_out_and_loads_the_row(tmp_path: Path) -> None:
    data = with_gazette()
    data["Parties"][0]["local_source_ref"] = "SRC-0404"
    output = load(tmp_path / "a.xlsx", data)
    assert "SRC-0404 on the Sources tab does not exist" in output
    assert "the local-language name is left out" in output
    assert cited(PARTY, "name.ml") == []
    assert len(cited(PARTY, "name.en")) == 1


def test_the_warning_mentions_the_name_only_when_there_is_one(tmp_path: Path) -> None:
    data = with_gazette()
    data["Elections"][0] |= {"local_source_ref": "SRC-0404", "name_local": None}
    output = load(tmp_path / "a.xlsx", data)
    assert "SRC-0404 on the Sources tab does not exist" in output
    assert "the local-language name is left out" not in output


def test_a_page_without_a_source_is_reported(tmp_path: Path) -> None:
    data = factory.rows()
    data["Parties"][0] |= {"page": 7, "local_page": 306}
    output = load(tmp_path / "a.xlsx", data)
    assert "a page is given but no source for the local-language name" in output
    ((_, link, page, _),) = cited(PARTY, "name.ml")
    assert (link, page) == (f"{factory.URL}/members.pdf", "7")


def test_a_front_can_cite_a_source_for_its_local_name(tmp_path: Path) -> None:
    data = with_gazette()
    data["Alliances"] = [
        {
            "row_ref": "ALL-0001",
            "name_en": "Test Front",
            "name_local": "ടെസ്റ്റ് മുന്നണി",
            "short_name": "TF",
            "source_ref": "SRC-0002",
            "local_source_ref": "SRC-0009",
            "local_page": 12,
        }
    ]
    load(tmp_path / "a.xlsx", data)
    assert [r[1:3] for r in cited(FRONT, "name.ml")] == [(GAZETTE, "12")]
    assert cited(FRONT, "name.en")[0][1] == f"{factory.URL}/members.pdf"


def test_an_election_keeps_its_name_when_the_local_language_is_english(tmp_path: Path) -> None:
    data = factory.rows()
    for tab in data.values():  # an English file has no names in another script
        for row in tab:
            row.pop("name_local", None)
    data["Sources"].append({**data["Sources"][0], "row_ref": "SRC-0009", "url": GAZETTE})
    data["Elections"][0]["local_source_ref"] = "SRC-0009"  # with no local name to cite it for
    load(tmp_path / "a.xlsx", data, language="English")
    assert shown_name("election_current", ELECTION) == {"en": "Test Assembly 2031"}
    ((_, link, _, _),) = cited(ELECTION, "name.en")
    assert link == f"{factory.URL}/form20.pdf"
    with connection.cursor() as cursor:  # rows that find the election by its name still load
        cursor.execute("SELECT count(*) FROM contest")
        assert cursor.fetchone() == (1,)


def test_a_file_without_the_new_columns_loads_as_before(tmp_path: Path) -> None:
    drop = frozenset({"local_source_ref", "local_page"})
    assert drop <= {key for _tab, key in LATER_COLUMNS}
    output = load(tmp_path / "a.xlsx", factory.rows(), drop=drop)
    assert "column is missing" not in output
    assert cited(BODY, "name.ml")[0][1] == f"{factory.URL}/form20.pdf"
    assert "ml" not in shown_name("election_current", ELECTION)
