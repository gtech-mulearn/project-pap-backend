"""Place page extras on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from pap.api.places import helpers
from pap.api.tests import pages
from pap.db.models import PlaceCurrent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    pages.add_district()
    report = pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    return report


def _place(client: Client, place_id: str) -> dict[str, Any]:
    data: dict[str, Any] = pages.get(client, f"places/{place_id}")["data"]
    return data


def test_district_page_and_browse(client: Client, loaded: str) -> None:
    assert "district 'Testdistrict' is not in the database" not in loaded
    district = _place(client, pages.DISTRICT)
    assert district["summary"]["local_body_count"] == 1
    assert district["summary"]["ward_count"] >= 1
    assert district["summary"]["assembly_seat_count"] == 1
    children = pages.get(client, "places", parent=pages.DISTRICT)["data"]
    assert [c["id"] for c in children] == [pages.BODY]  # the seat names no district here
    inside = {p["id"] for p in pages.get(client, "places", within=pages.DISTRICT)["data"]}
    assert {pages.BODY, pages.WARD3, pages.AC77} <= inside
    assert pages.DISTRICT not in inside
    assert _place(client, pages.WARD3)["district"]["id"] == pages.DISTRICT
    assert _place(client, pages.BODY)["district"]["id"] == pages.DISTRICT


def test_list_cards_name_the_head(client: Client, loaded: str) -> None:
    [body] = pages.get(client, "places", type="local_body")["data"]
    assert body["head"]["person"]["name"]["en"] == "Test Councillor Three"
    assert body["head"]["role"] == "chairperson"
    wards = pages.get(client, "places", parent=pages.BODY)["data"]
    ward3 = next(w for w in wards if w["id"] == pages.WARD3)
    assert ward3["head"]["role"] == "councillor"
    districts = pages.get(client, "places", type="district")["data"]
    district = next(d for d in districts if d["id"] == pages.DISTRICT)
    assert district["head"] is None


def test_ward_page_shows_sabha_visits(client: Client, loaded: str) -> None:
    [visit] = _place(client, pages.WARD3)["ward_sabha_visits"]
    assert visit["observed_on"]["value"] == "2026-01-20"
    assert visit["source_kind"] == "our_observation"
    assert _place(client, pages.BODY)["ward_sabha_visits"][0]["id"] == visit["id"]


def test_coverage_register(client: Client, loaded: str) -> None:
    [entry] = _place(client, pages.AC77)["coverage"]
    assert entry["state"] == "requested"
    assert entry["recorded_for"] == pages.AC77
    # A ward in the seat inherits the seat's entry.
    assert _place(client, pages.WARD3)["coverage"][0]["state"] == "requested"
    assert _place(client, pages.DISTRICT)["coverage"] == []


def test_district_lists_the_seats_recorded_in_it(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A seat whose districts name the district is a child of it, even with no local body
    loaded there, and its page names the district (22 Dec 2026)."""
    pages.add_district()
    data = pages.rows()
    data["Seats"][0]["districts"] = "Testdistrict"
    pages.load(tmp_path, data)
    pages.read_after_load(monkeypatch)
    children = {c["id"] for c in pages.get(client, "places", parent=pages.DISTRICT)["data"]}
    assert {pages.BODY, pages.AC77} <= children
    seat = _place(client, pages.AC77)
    assert seat["district"]["id"] == pages.DISTRICT
    assert [d["id"] for d in seat["districts"]] == [pages.DISTRICT]


def test_list_cards_count_as_the_place_page_does(client: Client, loaded: str) -> None:
    rows = list(PlaceCurrent.objects.all())
    assert {"ward", "local_body", "district"} <= {p.place_type_code for p in rows}
    together = helpers.card_counts(rows)
    for place in rows:
        alone = helpers.scope_counts(place)
        expected = (alone["local_body_count"], alone["ward_count"])
        assert together[place.entity_id] == expected, place.public_id
