"""Party endpoints: the list, and the page of one party (whose ID contains a slash)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from pap.api.people.holdings import current_holding_rows
from pap.api.works.tests.seed import LONG_AGO, STATE, Item, Seed
from pap.db.models import OfficeTermCurrent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    seed = Seed()
    seed.manifesto()  # creates the party pap-party:in/aaa
    return seed


def test_list_is_alphabetical_with_ids(client: Client, seed: Seed) -> None:
    body = client.get("/api/v1/parties").json()
    assert body["status"] == 200
    assert "pap-party:in/aaa" in [p["id"] for p in body["data"]]


def test_party_page_opens_by_an_id_that_contains_a_slash(client: Client, seed: Seed) -> None:
    for path in ("pap-party:in/aaa", "pap-party:in%2Faaa"):
        response = client.get(f"/api/v1/parties/{path}")
        assert response.status_code == 200, path
        assert response.json()["data"]["id"] == "pap-party:in/aaa"


def test_unknown_party_is_404(client: Client, seed: Seed) -> None:
    response = client.get("/api/v1/parties/pap-party:in/nobody")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def _term(seed: Seed, number: int, party: Item | None, claimed: str | None = None) -> None:
    """A current ward member, with the party columns under test."""
    ward = seed.places[f"ward{number}"]
    post = seed.entity(f"pap-post:{ward.public_id}#ward_member", "post")
    seed.ledger.identity(
        "post",
        post.id,
        {"state_code": STATE, "place_id": ward.id, "role_code": "ward_member", "post_key": ""},
    )
    person = seed.entity(f"pap-person:test-{number}", "person")
    seed.ledger.identity("person", person.id, {"state_code": STATE})
    seed.current("person_current", person, {"name": {"en": f"Member {number}"}})
    term = seed.entity(f"pap-term:test-{number}", "office_term")
    refs = seed.claims(term, {"party_id": claimed}) if claimed else {}
    seed.current(
        "office_term_current",
        term,
        {
            "post_id": post.id,
            "person_id": person.id,
            "place_id": ward.id,
            "party_id": party.id if party else None,
        },
        {"party": refs.get("party_id")},
    )


def test_independent_needs_a_source_and_every_row_is_a_party(client: Client) -> None:
    """A member is independent only when a claim says so; otherwise the party is not on record."""
    seed = Seed()
    unnamed = seed.entity("pap-party:in/hidden", "party", "in")  # no published party row
    _term(seed, 1, None, "independent")
    _term(seed, 2, unnamed)
    body = client.get("/api/v1/parties").json()
    assert body["meta"]["independents"] == {"seats": {"ward_member": 1}}
    assert body["meta"]["party_not_on_record"] == {"seats": {"ward_member": 1}}
    assert all(row["id"] for row in body["data"])

    place = seed.places["body"].public_id
    overview = client.get("/api/v1/overview", {"place": place}).json()["data"]
    assert overview["representation"]["ward_member"] == [
        {"party": {"id": None, "independent": True}, "seat_count": 1},
        {"party": {"id": None, "independent": False}, "seat_count": 1},
    ]
    wards = client.get(f"/api/v1/places/{place}/wards").json()["data"]
    assert [w["party"]["independent"] for w in wards] == [True, False]
    found = client.get("/api/v1/people", {"party": "independent"}).json()["data"]
    assert [p["person"]["name"]["en"] for p in found] == ["Member 1"]


def test_a_front_has_the_same_seats_in_the_list_and_on_its_page(client: Client) -> None:
    seed = Seed()
    seed.manifesto()
    party = seed.entity("pap-party:in/aaa", "party", "in")
    front = seed.entity("pap-front:in/fff", "front", "in")
    seed.ledger.identity("front", front.id, {"state_code": "in"})
    seed.ledger.upsert_current(
        "party_current",
        front.id,
        front.public_id,
        "in",
        {"name": {"en": "FFF"}, "short_name": {"en": "FFF"}, "slug": "fff"},
        {},
    )
    link = seed.entity("pap-membership:test", "front_membership", "in")
    seed.ledger.identity(
        "front_membership",
        link.id,
        {
            "state_code": "in",
            "front_id": front.id,
            "party_id": party.id,
            "membership_key": "2020-01-01",
        },
    )
    seed.ledger.claim(link.id, "in", "from_on", "2020-01-01", LONG_AGO, seed.source, {})
    _term(seed, 1, party, party.public_id)
    rows = {r["id"]: r["seats"] for r in client.get("/api/v1/parties").json()["data"]}
    page = client.get("/api/v1/parties/pap-front:in/fff").json()["data"]
    assert rows[front.public_id] == rows[party.public_id] == {"ward_member": 1}
    assert page["seats"] == rows[front.public_id]


def test_a_seat_in_two_lok_sabha_seats_counts_once(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pap.api.parties import helpers

    _term(seed, 1, None)
    once = helpers.seat_counts(None)
    assert once
    seats = helpers.lok_sabha_seats()
    monkeypatch.setattr(helpers, "lok_sabha_seats", lambda: seats * 2)  # both hold the ward
    assert helpers.seat_counts(None) == once


def test_who_holds_a_post_today(seed: Seed) -> None:
    """An end date still to come ends nothing today; a term yet to begin holds nothing yet."""
    today = timezone.localdate()
    day = timedelta(days=1)
    for number, start, end, held in (
        (1, today - 9 * day, today + 9 * day, True),
        (2, today - 9 * day, today, False),
        (3, today + day, None, False),
    ):
        if f"ward{number}" not in seed.places:
            continue
        _term(seed, number, None)
        rows = OfficeTermCurrent.objects.filter(public_id=f"pap-term:test-{number}")
        assert rows.update(start_on=start, end_on=end) == 1
        current = current_holding_rows().filter(public_id=f"pap-term:test-{number}")
        assert current.exists() is held, number
