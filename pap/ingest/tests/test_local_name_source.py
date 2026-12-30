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


def test_a_file_without_the_new_columns_loads_as_before(tmp_path: Path) -> None:
    drop = frozenset({"local_source_ref", "local_page"})
    assert drop <= {key for _tab, key in LATER_COLUMNS}
    output = load(tmp_path / "a.xlsx", factory.rows(), drop=drop)
    assert "column is missing" not in output
    assert cited(BODY, "name.ml")[0][1] == f"{factory.URL}/form20.pdf"
    assert "ml" not in shown_name("election_current", ELECTION)
