"""Election, people and party endpoints against the synthetic workbooks."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client

from pap.db.models import ElectionCurrent
from pap.ingest.ledger import Ledger
from pap.ingest.tests import factories
from pap.ingest.workbooks import SourceDef

pytestmark = [pytest.mark.db, pytest.mark.django_db]

AC77 = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"


@pytest.fixture
def loaded(tmp_path: Path) -> None:
    officials = factories.write(tmp_path / "officials.xlsx", factories.officials_rows())
    field = factories.write(tmp_path / "field.xlsx", factories.field_rows())
    call_command("load_workbook", str(officials), str(field))


def data(client: Client, path: str, **params: Any) -> Any:
    response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == 200, response.content
    return response.json()["data"]


def test_place_elections_and_contest_detail(client: Client, loaded: None) -> None:
    contests = data(client, f"places/{AC77}/elections")
    assert contests[0]["candidates"][0]["position"] == 1
    again = data(client, "contests/" + quote(contests[0]["id"], safe=":/"))
    assert again == contests[0]


def test_an_election_shows_its_polling_and_counting_dates(client: Client, loaded: None) -> None:
    stored = ElectionCurrent.objects.exclude(count_on=None).get()
    path = "elections/" + quote(stored.public_id, safe=":/")
    # The workbooks of this test do not say when the poll was.
    assert data(client, "elections")[0]["poll_on"] is None
    assert data(client, path)["poll_on"] is None
    ElectionCurrent.objects.filter(pk=stored.pk).update(poll_from=date(2026, 4, 9))
    for shown in (data(client, "elections")[0], data(client, path)):
        assert shown["poll_on"] == "2026-04-09"
        assert shown["count_on"] == str(stored.count_on)


def _take_back_the_result(candidacy_id: str) -> None:
    """The recorded result cleared by a later claim. (The workbook loader refuses a contest
    without a winner, so a file cannot make one.)"""
    ledger = Ledger(connection.cursor(), connection.connection)
    ledger.act_as("importer")
    source = ledger.source(
        SourceDef("order", "Test order", "Test office", "https://example.test/o.pdf", "other"), "kl"
    )
    candidacy = ledger.entity(candidacy_id, "candidacy", "kl")
    ledger.claim(candidacy, "kl", "result", None, date.today(), source, {})


def test_contest_without_a_recorded_winner(client: Client, loaded: None) -> None:
    winner = data(client, f"places/{AC77}/elections")[0]["candidates"][0]
    assert winner["declared_winner"]["value"] is True
    _take_back_the_result(winner["candidacy_id"])
    contest = data(client, f"places/{AC77}/elections")[0]
    assert contest["margin_votes"] is None
    assert contest["candidates"][0]["position"] == 1  # the votes are still shown
    assert [c["declared_winner"] for c in contest["candidates"]] == [None, None, None]
    person = data(client, f"people/{contest['candidates'][0]['person']['id']}")
    assert person["elections"][0]["declared_winner"] is None


def test_contest_with_a_recorded_winner(client: Client, loaded: None) -> None:
    contest = data(client, f"places/{AC77}/elections")[0]
    winner, *others = contest["candidates"]
    assert winner["declared_winner"]["value"] is True and winner["declared_winner"]["source"]
    assert [c["declared_winner"] for c in others] == [{"value": False}, {"value": False}]
    person = data(client, f"people/{others[0]['person']['id']}")
    assert person["elections"][0]["declared_winner"] is False


def test_bad_year_and_unknown_ids(client: Client, loaded: None) -> None:
    assert client.get("/api/v1/contests", {"year": "abc"}).status_code == 400
    assert client.get("/api/v1/elections/pap-election:nope").status_code == 404
    assert client.get("/api/v1/contests/pap-contest:nope").status_code == 404
    assert client.get("/api/v1/people/pap-person:nope").status_code == 404
    assert client.get("/api/v1/parties/pap-party:nope").status_code == 404
    assert client.get(f"/api/v1/places/{AC77}/elections", {"on": "2026-01-01"}).status_code == 501


def test_people_party_filter_and_person_page(client: Client, loaded: None) -> None:
    everyone = data(client, "people")
    assert everyone
    independents = data(client, "people", party="independent")
    assert all(p["party"]["value"] == {"id": None, "independent": True} for p in independents)
    person = data(client, f"people/{everyone[0]['person']['id']}")
    assert person["coverage"]["affidavits"] == "not_added_yet"
    names = [p["short_name"]["en"] for p in data(client, "parties") if p["id"]]
    assert names == sorted(names)
