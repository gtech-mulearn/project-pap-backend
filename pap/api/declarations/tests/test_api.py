"""Declaration endpoints, on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest
from django.test import Client

from pap.api.tests import pages

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    report = pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    return report


def _person_id(client: Client) -> str:
    rows = pages.get(client, "people", place=pages.AC77, election_type="assembly")["data"]
    return str(rows[0]["person"]["id"])


def test_the_page_workbook_loads_without_skipped_rows(loaded: str) -> None:
    assert "Problems: 0 reject, 0 skip" in loaded


def test_person_page_lists_the_affidavit_and_its_summary(client: Client, loaded: str) -> None:
    person = pages.get(client, f"people/{_person_id(client)}")["data"]
    assert person["coverage"]["affidavits"] == "available"
    assert len(person["affidavits"]) == 1
    card = person["declaration"]
    assert card["id"] == person["affidavits"][0]["id"]
    assert card["election"]["id"] == pages.ELECTION
    assert card["seat"]["id"] == pages.AC77
    assert card["age"]["value"] == 51
    assert card["highest_education"]["value"] == "graduate"
    assert card["declared_case_count"]["value"] == 0
    # Workbook amounts are rupees, stored as paise; the subtotal line is not counted again.
    assert card["totals"] == {
        "movable_paise": 5_000_000,
        "immovable_paise": 250_000_000,
        "assets_paise": 255_000_000,
        "liabilities_paise": 12_000_000,
    }


def test_full_declaration(client: Client, loaded: str) -> None:
    person_id = _person_id(client)
    summary = pages.get(client, "affidavits", person=person_id)["data"]
    assert len(summary) == 1
    data = pages.get(client, f"affidavits/{quote(summary[0]['id'], safe='')}")["data"]
    assert data["person"]["id"] == person_id
    assert data["party"]["value"]["short_name"] == {"en": "TPA"}
    assert data["name_in_affidavit"]["value"] == "Test Candidate One"
    assert data["filed_on"]["value"] == "2031-03-20"
    assert data["filed_on"]["verified"] is False  # the "?"
    assert [e["qualification"]["value"] for e in data["education"]] == [{"en": "BA Economics"}]
    assert {(a["kind"], a["owner"], a["is_subtotal"]) for a in data["assets"]} == {
        ("movable", "self", False),
        ("immovable", "spouse", False),
        ("movable", "self", True),
    }
    assert data["liabilities"][0]["amount_paise"]["value"] == 12_000_000
    case = data["cases"][0]
    assert case["declared_status"]["value"] == "pending"
    assert case["convicted"]["value"] is False
    assert case["court"]["value"] == {"en": "Test Magistrate Court"}
    # The court check is kept beside the declared status, never instead of it.
    assert case["court_check"]["status"]["value"] == "pending"
    assert case["court_check"]["next_hearing_on"] == "2031-07-01"
    assert data["source"]["title"] == {"en": "Affidavit, Test Candidate One"}
    assert data["source"]["source_url"].endswith("/affidavit.pdf")


def test_unknown_affidavit_and_missing_person(client: Client, loaded: str) -> None:
    pages.get(client, "affidavits/pap-affidavit:nothing", status=404)
    pages.get(client, "affidavits", status=400)
    pages.get(client, "affidavits", status=404, person="pap-person:nobody")
