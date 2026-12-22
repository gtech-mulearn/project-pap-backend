"""B1 overview of a place: representation, works by status, promises by topic."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.test import Client

from pap.api.works.tests.seed import Seed
from pap.ingest.tests import factories

pytestmark = [pytest.mark.db, pytest.mark.django_db]

PC = "ocd-division/country:in/state:kl/delimitation:2008/pc:12"
AC77 = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"


def call(client: Client, **params: Any) -> Any:
    return client.get("/api/v1/overview", params)


def test_empty_state_says_not_added_yet(client: Client) -> None:
    Seed()
    response = call(client, place=PC)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["place"] == {"id": PC, "name": {"en": "Seat PC 12"}}
    assert data["people_in_office"] == 0
    assert data["representation"] == {
        "mp": [],
        "mla": [],
        "local_body_head": [],
        "ward_member": [],
    }
    assert data["works_by_status"] == {} and data["promises_by_topic"] == []
    assert data["coverage"] == {
        "works": "not_added_yet",
        "promises": "not_added_yet",
        "funds": "not_added_yet",
    }


def test_works_and_promises_are_counted_from_the_places_below(client: Client) -> None:
    seed = Seed()
    work = seed.work("w1", places=("ward1",))
    seed.event(work, "e1", "administrative_sanction", seed.ago(30), 100)
    seed.work("w2", places=("ward2",))
    seed.work("elsewhere", places=("other_ac",))
    seed.topic("roads", "Roads")
    manifesto = seed.manifesto()
    seed.promise(manifesto, 1, places=("ward1",), topic="roads")
    seed.promise(manifesto, 2, places=("ward2",), topic="roads")
    data = call(client, place=PC).json()["data"]
    assert data["works_by_status"] == {"in_progress": 1, "no_record": 2}
    assert data["promises_by_topic"] == [
        {"topic_code": "roads", "status_code": "no_record", "n": 2}
    ]
    assert data["coverage"]["works"] == "available"
    assert data["coverage"]["promises"] == "available"
    ward = call(client, place="ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1")
    assert ward.json()["data"]["works_by_status"] == {"in_progress": 1}


def test_representation_counts_seats_per_party(client: Client, tmp_path: Path) -> None:
    officials = factories.write(tmp_path / "officials.xlsx", factories.officials_rows())
    field = factories.write(tmp_path / "field.xlsx", factories.field_rows())
    call_command("load_workbook", str(officials), str(field))
    data = call(client, place=AC77).json()["data"]
    assert data["people_in_office"] >= 1
    mla = data["representation"]["mla"]
    assert mla == [
        {"party": {"id": mla[0]["party"]["id"], "short_name": {"en": "AAA"}}, "seat_count": 1}
    ]
    assert mla[0]["party"]["id"]
    assert set(data["representation"]) == {"mp", "mla", "local_body_head", "ward_member"}


def test_bad_parameters(client: Client) -> None:
    Seed()
    assert call(client).status_code == 400
    assert call(client, place="").status_code == 400
    missing = call(client, place="ocd-division/country:in/state:kl/delimitation:2008/ac:99")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert call(client, place=PC, lang="fr").status_code == 400


def test_funds_coverage_agrees_with_the_funds_page(client: Client) -> None:
    seed = Seed()
    seed.position(seed.scheme("mplads", "MPLADS"), "pc", 2025, allocated=100)
    seed.loan("l1", "Bank", 50)
    for place, expected in (("pc", "available"), ("ac", "not_added_yet"), ("body", None)):
        place_id = seed.places[place].public_id
        funds = client.get("/api/v1/funds", {"place": place_id}).json()["data"]["coverage"]
        assert call(client, place=place_id).json()["data"]["coverage"]["funds"] == funds["funds"]
        if expected:
            assert funds["funds"] == expected
