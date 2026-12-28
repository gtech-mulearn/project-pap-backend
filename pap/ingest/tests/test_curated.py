"""The sourced facts kept in the repository (pap/ingest/curated.py, issues #61, #62 and #75): they
come back on a newly built database, are added once, and never replace what is on record."""

from __future__ import annotations

import copy
import io
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import DEFAULT_DB_ALIAS, connection
from django.test import Client, override_settings

from pap.accounts.tests.staff import make_user, signed_in
from pap.api.tests import pages
from pap.ingest import curated
from pap.ingest.ledger import verify_chain
from pap.staff.tests.test_edits import ON, REASON, send, url

STATE = "ocd-division/country:in/state:kl"
VICE = f"pap-term:{pages.BODY}#vice_chairperson@2025"
SITE = {
    "url": "https://example.org/testtown",
    "title": "Official website, Testtown Municipality",
    "publisher": "Testtown Municipality",
    "record_type": "web_page",
}
HEAD = {
    "local_body": "mty:999001",
    "role": "vice_chairperson",
    "ward": 3,
    "name": "TEST councillor three",
    "term": "2025",
    "source": SITE,
    "party": {"value": "independent", "source": SITE},
    "start_on": {"value": "2025-12-27", "source": SITE},
}


def test_the_kept_facts_are_complete() -> None:
    data = curated.facts("kl")
    assert data is not None
    heads = data["local_body_heads"]
    assert len({(h["local_body"], h["role"]) for h in heads}) == len(heads) == 46
    assert len({h["local_body"] for h in heads}) == 23
    codes = [d["lgd_code"] for d in data["districts"]]
    assert codes == [str(code) for code in range(554, 568)]
    cited = heads + data["state_names"] + data["districts"] + [h["party"] for h in heads]
    assert all(row["source"]["url"].startswith("https://") for row in cited)
    assert {r["field"]: r["value"] for r in data["state_names"]} == {
        "name.en": "Keralam",
        "name.ml": "കേരളം",
    }
    assert curated.facts("tn") is None


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db: None) -> dict[str, Any]:
    """A database built by the loader alone, whose council has no vice chairperson."""
    cache.clear()
    data = copy.deepcopy(curated.facts("kl"))
    assert data is not None
    data["local_body_heads"].append(copy.deepcopy(HEAD))
    monkeypatch.setattr(curated, "facts", lambda state="kl": data)
    pages.add_district()
    pages.load(tmp_path)
    return data


def claims() -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM claim")
        return int(cursor.fetchone()[0])


@pytest.mark.db
def test_a_new_database_gets_the_state_name_and_the_head(
    client: Client, loaded: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    pages.read_after_load(monkeypatch)
    name = pages.get(client, f"places/{STATE}")["data"]["name"]
    assert name["value"] == {"en": "Keralam", "ml": "കേരളം"}
    assert name["claim_id"] and name["source"] and name["source_url"]
    path = f"places/{pages.BODY}/representatives"
    (vice,) = pages.get(client, path, level="local_body_deputy")["data"]
    assert (vice["role"], vice["start_on"]["value"]) == ("vice_chairperson", "2025-12-27")
    assert vice["person"]["name"]["en"] == "Test Councillor Three"
    with connection.cursor() as cursor:
        assert verify_chain(cursor) == []


@pytest.mark.db
def test_a_second_run_adds_nothing(loaded: dict[str, Any]) -> None:
    before = claims()
    again = curated.apply(DEFAULT_DB_ALIAS)
    # The state's two names, 14 districts and a head.
    assert (again.added, again.problems, again.already) == (
        [],
        [],
        17,
    )
    assert again.not_loaded == 46  # the pilot's councils are not in the test workbook
    assert claims() == before


@pytest.mark.db
def test_a_new_database_gets_the_districts(
    client: Client, loaded: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    pages.read_after_load(monkeypatch)
    rows = pages.get(client, "places", type="district")["data"]
    kept = [r for r in rows if r["id"] != pages.DISTRICT]
    assert len(kept) == 14
    ernakulam = pages.get(client, f"places/{STATE}/district:555")["data"]
    assert ernakulam["slug"] == "ernakulam"
    assert ernakulam["name"]["value"] == {"en": "Ernakulam", "ml": "എറണാകുളം"}
    assert ernakulam["name"]["source_url"] == "https://www.wikidata.org/wiki/Q1356097"


@pytest.mark.db
def test_a_first_upload_links_places_to_the_kept_districts(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db: None
) -> None:
    """Nobody adds a district by hand: the upload adds them before it reads the sheet."""
    cache.clear()
    rows = pages.rows()
    rows["Seats"] = [{**row, "districts": "Ernakulam; Thrissur"} for row in rows["Seats"]]
    rows["Local bodies"] = [{**row, "district": "Ernakulam"} for row in rows["Local bodies"]]
    report = pages.load(tmp_path, rows)
    assert "districts: 14 of 14" in report
    bodies, seats = len(rows["Local bodies"]), len(rows["Seats"])
    assert f"local bodies that name their district: {bodies} of {bodies}" in report
    assert f"seats that name their district: {seats} of {seats}" in report
    pages.read_after_load(monkeypatch)
    body = pages.get(client, f"places/{pages.BODY}")["data"]
    assert body["district"]["id"] == f"{STATE}/district:555"
    with connection.cursor() as cursor:
        assert verify_chain(cursor) == []


@pytest.mark.db
@override_settings(**ON)
def test_an_editors_change_is_kept(loaded: dict[str, Any]) -> None:
    client = signed_in(make_user("test.admin"))
    changed = send(
        client,
        "patch",
        url(STATE),
        {"values": {"name.en": "Keralam State"}, "reason": REASON, "source": SITE},
    )
    assert changed.status_code == 200, changed.content
    gone = send(client, "delete", url(VICE), {"reason": REASON})
    assert gone.status_code == 200, gone.content
    assert curated.apply(DEFAULT_DB_ALIAS).added == []
    assert pages.get(client, f"places/{STATE}")["data"]["name"]["value"]["en"] == "Keralam State"


@pytest.mark.db
def test_another_person_in_the_ward_is_not_made_head(loaded: dict[str, Any]) -> None:
    loaded["local_body_heads"].append({**HEAD, "role": "president", "name": "Somebody Else"})
    before = claims()
    out = io.StringIO()
    with pytest.raises(CommandError, match="1 fact"):
        call_command("load_curated_facts", stdout=out)
    assert "Somebody Else is not the member on record for ward 3" in out.getvalue()
    assert claims() == before


@pytest.mark.db
def test_check_writes_nothing(loaded: dict[str, Any]) -> None:
    # A second holder needs its own post, so the check has something to add.
    loaded["local_body_heads"].append({**HEAD, "role": "deputy_mayor"})
    before = claims()
    out = io.StringIO()
    call_command("load_curated_facts", "--check", stdout=out)
    assert "1 added" in out.getvalue() and "nothing was written" in out.getvalue()
    assert claims() == before
