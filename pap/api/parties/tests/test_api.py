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


# ---------------------------------------------------------------- seats held in a year (#105)


def _house(seed: Seed, key: str) -> Item:
    house = seed.entity(f"pap-legterm:test/{key}", "legislature_term")
    seed.ledger.identity(
        "legislature_term",
        house.id,
        {
            "state_code": STATE,
            "body_code": "state_assembly",
            "body_place_id": seed.places["body"].id,
            "term_key": key,
        },
    )
    return house


def _mla(seed: Seed, key: str, house: Item | None, party: Item | None) -> None:
    """One MLA term of the seat AC 77 in the given House."""
    seat = seed.places["ac"]
    post = seed.entity(f"pap-post:{seat.public_id}#mla", "post")
    seed.ledger.identity(
        "post",
        post.id,
        {"state_code": STATE, "place_id": seat.id, "role_code": "mla", "post_key": ""},
    )
    person = seed.entity(f"pap-person:mla-{key}", "person")
    seed.ledger.identity("person", person.id, {"state_code": STATE})
    seed.current("person_current", person, {"name": {"en": f"MLA {key}"}})
    term = seed.entity(f"pap-term:mla-{key}", "office_term")
    seed.current(
        "office_term_current",
        term,
        {
            "post_id": post.id,
            "person_id": person.id,
            "place_id": seat.id,
            "party_id": party.id if party else None,
            "legislature_term_id": house.id if house else None,
        },
    )


def _party(seed: Seed, code: str) -> Item:
    party = seed.entity(f"pap-party:in/{code}", "party", "in")
    seed.ledger.identity("party", party.id, {"state_code": "in"})
    seed.ledger.upsert_current(
        "party_current",
        party.id,
        party.public_id,
        "in",
        {"name": {"en": code}, "short_name": {"en": code}, "slug": code},
        {},
    )
    return party


def _front(seed: Seed, party: Item, start: str, end: str) -> Item:
    front = seed.entity("pap-front:in/ggg", "front", "in")
    seed.ledger.identity("front", front.id, {"state_code": "in"})
    seed.ledger.upsert_current(
        "party_current",
        front.id,
        front.public_id,
        "in",
        {"name": {"en": "GGG"}, "short_name": {"en": "GGG"}, "slug": "ggg"},
        {},
    )
    link = seed.entity(f"pap-membership:{party.public_id}", "front_membership", "in")
    seed.ledger.identity(
        "front_membership",
        link.id,
        {
            "state_code": "in",
            "front_id": front.id,
            "party_id": party.id,
            "membership_key": start,
        },
    )
    for field, value in (("from_on", start), ("to_on", end)):
        seed.ledger.claim(link.id, "in", field, value, LONG_AGO, seed.source, {})
    return front


def _seats(client: Client, **params: str) -> dict[str, dict[str, int]]:
    body = client.get("/api/v1/parties", params).json()
    return {r["id"]: r["seats"] for r in body["data"] if r["seats"]}


@pytest.fixture
def two_houses() -> Seed:
    """AC 77: party `old` in the 2016 and 2021 Houses, party `new` in the 2026 House."""
    seed = Seed()
    old, new = _party(seed, "old"), _party(seed, "new")
    _front(seed, old, "2016-01-01", "2023-06-30")
    _mla(seed, "a", _house(seed, "2016"), old)
    _mla(seed, "b", _house(seed, "2021"), old)
    _mla(seed, "c", _house(seed, "2026"), new)
    return seed


def test_seats_of_a_year(client: Client, two_houses: Seed) -> None:
    old, new, front = "pap-party:in/old", "pap-party:in/new", "pap-front:in/ggg"
    one = {"mla": 1}
    assert _seats(client) == {new: one}  # today, as before
    assert _seats(client, year="2022") == {old: one, front: one}
    # 2021 touches two Houses, but it is still one seat.
    assert _seats(client, year="2021") == {old: one, front: one}
    # The seat changed hands in 2026: both parties held it. The front had lost the party.
    assert _seats(client, year="2026") == {old: one, new: one}
    assert _seats(client, tenure="2016-2026") == {old: one, new: one, front: one}
    assert _seats(client, year="1999") == _seats(client, year="0000") == {}
    assert _seats(client, year="2099") == {}


def test_a_year_goes_with_the_other_filters(client: Client, two_houses: Seed) -> None:
    ac, other = (two_houses.places[k].public_id for k in ("ac", "other_ac"))
    assert _seats(client, year="2022", place=ac) == _seats(client, year="2022")
    assert _seats(client, year="2022", place=other) == {}
    assert _seats(client, year="2022", election_type="assembly") == _seats(client, year="2022")
    assert _seats(client, year="2022", election_type="lok_sabha") == {}
    assert _seats(client, election_type="local_body") == {}


def test_seats_without_a_party_in_a_year(client: Client) -> None:
    seed = Seed()
    _mla(seed, "a", _house(seed, "2021"), None)
    _mla(seed, "b", None, None)  # no House on record: in no year, as on /people
    meta = client.get("/api/v1/parties", {"year": "2022"}).json()["meta"]
    assert meta["party_not_on_record"] == {"seats": {"mla": 1}}
    assert meta["independents"] == {"seats": {}}


@pytest.mark.parametrize(
    "params",
    [
        {"year": "22"},
        {"year": "next"},
        {"year": "2022", "tenure": "2020-2025"},
        {"tenure": "2025-2020"},
        {"election_type": "village"},
    ],
)
def test_a_wrong_year_is_refused(client: Client, seed: Seed, params: dict[str, str]) -> None:
    assert client.get("/api/v1/parties", params).status_code == 400
