"""Adding elections, contests, candidacies, House terms, office terms and party positions
through the staff edit API.

Each gets the ID the collection loader would mint: an election from its authority, state,
poll month and kind (a by-election names its seat), a contest from its election and seat, a
candidacy from its contest and person, a House term from its House and term key, an office
term from its post and term key. What makes the ID is fixed once added. A seat must fit its
election, an office term the House its post sits in, and a post keeps one holder at a time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url
from pap.staff.tests.test_new_places import add

pytestmark = [pytest.mark.db, pytest.mark.django_db]

STATE = ids.state("kl")
MLA_POST = ids.post(pages.AC77, "mla")
BYE = "pap-election:eci/kl/2033-02/ac-bye-77"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def one(sql: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def party_tpa() -> str:
    return str(one("SELECT public_id FROM party_current WHERE short_name ->> 'en' = 'TPA'")[0])


def by_election(client: Client, seat: int = 77, **extra: Any) -> Any:
    return add(
        client,
        "election",
        {
            "authority_code": "eci",
            "election_type_code": "ac_bye",
            "seat_number": seat,
            "name.en": f"Testac by-election {seat} 2033",
            "poll_on": "2033-02-10",
            "count_on": "2033-02-13",
        },
        **extra,
    )


@override_settings(**ON)
def test_add_an_election_with_the_loaders_id(client: Client, loaded: None) -> None:
    response = by_election(client)
    assert response.status_code == 201, response.json()
    assert response.json()["data"]["id"] == BYE
    row = one(
        "SELECT name ->> 'en', authority_code, election_type_code, election_year, poll_from, "
        "count_on FROM election_current WHERE public_id = %s",
        BYE,
    )
    assert row[:4] == ("Testac by-election 77 2033", "eci", "ac_bye", 2033)
    assert (str(row[4]), str(row[5])) == ("2033-02-10", "2033-02-13")
    # A Lok Sabha poll is national.
    national = add(
        client,
        "election",
        {
            "authority_code": "eci",
            "election_type_code": "pc_general",
            "name.en": "Lok Sabha 2034",
            "poll_on": "2034-04-19",
        },
    )
    assert national.status_code == 201, national.json()
    assert national.json()["data"]["id"] == "pap-election:eci/in/2034-04/pc-general"


@override_settings(**ON)
def test_an_election_is_checked_before_it_is_added(client: Client, loaded: None) -> None:
    base = {"name.en": "Another poll", "poll_on": "2035-01-10"}
    wrong_body = add(
        client, "election", {**base, "authority_code": "sec", "election_type_code": "ac_general"}
    )
    assert wrong_body.status_code == 422
    assert "authority_code" in problems(wrong_body)
    no_seat = add(
        client, "election", {**base, "authority_code": "eci", "election_type_code": "ac_bye"}
    )
    assert "seat_number" in problems(no_seat)
    seat_on_general = add(
        client,
        "election",
        {**base, "authority_code": "eci", "election_type_code": "ac_general", "seat_number": 4},
    )
    assert "seat_number" in problems(seat_on_general)
    # The loader's election is "Test Assembly 2031": the same name again is likely the same.
    same = add(
        client,
        "election",
        {
            "authority_code": "eci",
            "election_type_code": "ac_general",
            "name.en": "Test Assembly election 2031",
            "poll_on": "2031-03-01",
        },
    )
    assert same.status_code == 409
    assert same.json()["error"]["code"] == "possible_duplicate"
    assert same.json()["error"]["details"]["same_name"][0]["id"] == pages.ELECTION
    # Checking only adds nothing.
    preview = by_election(client, check="1")
    assert preview.status_code == 200 and preview.json()["data"]["saved"] is False
    assert one("SELECT 1 FROM entity WHERE public_id = %s", BYE) is None
    assert by_election(client).status_code == 201
    again = by_election(client)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "exists"


@override_settings(**ON)
def test_the_poll_month_stays_the_one_in_the_id(client: Client, loaded: None) -> None:
    def poll(day: str) -> Any:
        return send(
            client, "patch", url(pages.ELECTION), {"values": {"poll_on": day}, "reason": REASON}
        )

    assert poll("2031-04-20").status_code == 200
    moved = poll("2031-05-01")
    assert moved.status_code == 422
    assert "2031-04" in problems(moved)["poll_on"]
    keys = send(
        client,
        "patch",
        url(pages.ELECTION),
        {"values": {"election_type_code": "ac_bye"}, "reason": REASON},
    )
    assert keys.status_code == 422
    assert keys.json()["error"]["code"] == "part_of_id"


@override_settings(**ON)
def test_a_contest_seat_fits_its_election(client: Client, loaded: None) -> None:
    assert by_election(client).status_code == 201
    lok_sabha_seat = add(client, "contest", {"election_id": BYE, "seat_id": pages.PC12})
    assert lok_sabha_seat.status_code == 422
    assert "Assembly seat" in problems(lok_sabha_seat)["seat_id"]
    ward = add(client, "contest", {"election_id": BYE, "seat_id": pages.WARD3})
    assert ward.status_code == 422
    response = add(client, "contest", {"election_id": BYE, "seat_id": pages.AC77})
    assert response.status_code == 201, response.json()
    contest = response.json()["data"]["id"]
    assert contest == ids.contest(BYE, pages.AC77)
    assert add(client, "contest", {"election_id": BYE, "seat_id": pages.AC77}).status_code == 409
    # A by-election fills the seat its ID names.
    assert by_election(client, seat=78).status_code == 201
    other = "pap-election:eci/kl/2033-02/ac-bye-78"
    elsewhere = add(client, "contest", {"election_id": other, "seat_id": pages.AC77})
    assert elsewhere.status_code == 422
    assert "78" in problems(elsewhere)["seat_id"]


@override_settings(**ON)
def test_a_candidate_stands_once_in_a_contest(client: Client, loaded: None) -> None:
    assert by_election(client).status_code == 201
    contest = add(client, "contest", {"election_id": BYE, "seat_id": pages.AC77}).json()["data"][
        "id"
    ]
    who = person_id("Test Candidate Two")
    response = add(
        client,
        "candidacy",
        {
            "contest_id": contest,
            "person_id": who,
            "party_id": "independent",
            "votes_evm": 100,
            "votes_postal": 2,
            "votes_total": 102,
        },
    )
    assert response.status_code == 201, response.json()
    assert response.json()["data"]["id"] == ids.candidacy(contest, who)
    assert set(response.json()["data"]["values"]) == {
        "party_id",
        "votes_evm",
        "votes_postal",
        "votes_total",
    }
    again = add(client, "candidacy", {"contest_id": contest, "person_id": who})
    assert again.status_code == 409
    sums = add(
        client,
        "candidacy",
        {
            "contest_id": contest,
            "person_id": person_id("Test Candidate One"),
            "votes_evm": 10,
            "votes_postal": 1,
            "votes_total": 12,
        },
    )
    assert sums.status_code == 422
    assert "votes_total" in problems(sums)
    # The contest now holds a candidate: withdrawing it takes the candidacy along.
    alone = send(client, "delete", url(contest), {"reason": REASON})
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    gone = send(client, "delete", url(contest), {"reason": REASON, "cascade": True})
    assert gone.status_code == 200, gone.json()
    assert ids.candidacy(contest, who) in gone.json()["data"]["also"]


@override_settings(**ON)
def test_house_terms_take_the_loaders_keys(client: Client, loaded: None) -> None:
    later = add(
        client,
        "legislature_term",
        {"body_code": "state_assembly", "name.en": "21st Test Assembly", "start_on": "2036-05-10"},
    )
    assert later.status_code == 201, later.json()
    assert later.json()["data"]["id"] == ids.legislature_term(STATE, "state_assembly", "2036")
    # The loader's term of 2031 (from its election) is there already: the same key is that
    # term, another key from the same year is likely it too.
    same_key = add(
        client, "legislature_term", {"body_code": "state_assembly", "start_on": "2031-06-01"}
    )
    assert same_key.status_code == 409
    assert same_key.json()["error"]["code"] == "exists"
    same_year = add(
        client,
        "legislature_term",
        {"body_code": "state_assembly", "start_on": "2031-06-01", "term_key": "2031-b"},
    )
    assert same_year.status_code == 409
    assert same_year.json()["error"]["code"] == "possible_duplicate"
    by_poll = add(
        client, "legislature_term", {"body_code": "state_assembly", "election_id": pages.ELECTION}
    )
    assert by_poll.status_code == 409
    assert by_poll.json()["error"]["code"] == "exists"
    wrong_house = add(
        client, "legislature_term", {"body_code": "lok_sabha", "election_id": pages.ELECTION}
    )
    assert wrong_house.status_code == 422
    assert "election_id" in problems(wrong_house)
    no_body = add(
        client, "legislature_term", {"body_code": "local_council", "start_on": "2025-12-21"}
    )
    assert "body_place_id" in problems(no_body)
    stray = add(
        client,
        "legislature_term",
        {"body_code": "lok_sabha", "body_place_id": pages.BODY, "start_on": "2034-06-01"},
    )
    assert "body_place_id" in problems(stray)
    council = add(
        client,
        "legislature_term",
        {
            "body_code": "local_council",
            "body_place_id": pages.BODY,
            "start_on": "2025-12-21",
            "end_on": "2030-12-20",
        },
    )
    assert council.status_code == 201, council.json()
    assert council.json()["data"]["id"] == ids.legislature_term(
        pages.BODY, "local_council", "2025-2030"
    )
    lok_sabha = add(
        client, "legislature_term", {"body_code": "lok_sabha", "start_on": "2034-06-01"}
    )
    assert lok_sabha.status_code == 201, lok_sabha.json()
    assert lok_sabha.json()["data"]["id"] == ids.legislature_term(
        ids.state("in"), "lok_sabha", "2034"
    )
    assert add(client, "legislature_term", {"body_code": "lok_sabha"}).status_code == 422
    bad_key = add(client, "legislature_term", {"body_code": "lok_sabha", "term_key": "Next Term"})
    assert "term_key" in problems(bad_key)


@override_settings(**ON)
def test_add_an_office_term_in_its_house(client: Client, loaded: None) -> None:
    house = add(
        client, "legislature_term", {"body_code": "state_assembly", "start_on": "2036-05-10"}
    ).json()["data"]["id"]
    who = person_id("Test Candidate Two")
    # The loader's MLA term of 2031 is open: it ends before the next one starts.
    closed = send(
        client,
        "patch",
        url(f"pap-term:{pages.AC77}#mla@2031"),
        {"values": {"end_on": "2036-05-04", "end_kind_code": "term_end"}, "reason": REASON},
    )
    assert closed.status_code == 200, closed.json()
    values = {
        "post_id": MLA_POST,
        "legislature_term_id": house,
        "person_id": who,
        "party_id": "independent",
        "start_on": "2036-05-20",
        "start_kind_code": "elected",
    }
    response = add(client, "office_term", values)
    assert response.status_code == 201, response.json()
    term = response.json()["data"]["id"]
    assert term == ids.office_term(MLA_POST, "2036")
    row = one(
        "SELECT c.legislature_term_id = h.id, c.person_id = p.id, c.start_on, "
        "c.start_kind_code FROM office_term_current c, entity h, entity p "
        "WHERE c.public_id = %s AND h.public_id = %s AND p.public_id = %s",
        term,
        house,
        who,
    )
    assert row[:2] == (True, True)
    assert (str(row[2]), row[3]) == ("2036-05-20", "elected")
    # The same post and House term again: one holder, unless a key tells a successor apart.
    again = add(client, "office_term", values)
    assert again.status_code == 409
    assert "Test Candidate Two" in again.json()["error"]["message"]
    successor = add(
        client,
        "office_term",
        {
            **values,
            "term_key": "2036-2",
            "start_on": "2038-01-10",
            "start_kind_code": "by_election",
        },
    )
    assert successor.status_code == 422
    assert "overlap" in problems(successor)["start_on"]
    ended = send(
        client,
        "patch",
        url(term),
        {"values": {"end_on": "2037-11-30", "end_kind_code": "died"}, "reason": REASON},
    )
    assert ended.status_code == 200, ended.json()
    successor = add(
        client,
        "office_term",
        {
            **values,
            "term_key": "2036-2",
            "start_on": "2038-01-10",
            "start_kind_code": "by_election",
        },
    )
    assert successor.status_code == 201, successor.json()
    assert successor.json()["data"]["id"] == ids.office_term(MLA_POST, "2036-2")


@override_settings(**ON)
def test_an_office_term_sits_in_the_house_of_its_post(client: Client, loaded: None) -> None:
    council = add(
        client,
        "legislature_term",
        {
            "body_code": "local_council",
            "body_place_id": pages.BODY,
            "start_on": "2030-12-21",
            "end_on": "2035-12-20",
        },
    ).json()["data"]["id"]
    who = person_id("Test Candidate Two")
    wrong = add(
        client,
        "office_term",
        {"post_id": MLA_POST, "legislature_term_id": council, "person_id": who},
    )
    assert wrong.status_code == 422
    assert "legislature_term_id" in problems(wrong)
    undated = add(client, "office_term", {"post_id": MLA_POST, "person_id": who})
    assert undated.status_code == 422
    assert "start_on" in problems(undated)
    # The loaded councillor of ward 3 still sits; a ward member post of that ward is free.
    member_post = add(client, "post", {"place_id": pages.WARD3, "role_code": "ward_member"})
    assert member_post.status_code == 201, member_post.json()
    member = member_post.json()["data"]["id"]
    councillor = add(
        client,
        "office_term",
        {
            "post_id": member,
            "legislature_term_id": council,
            "person_id": who,
            "start_on": "2030-12-21",
        },
    )
    assert councillor.status_code == 201, councillor.json()
    assert councillor.json()["data"]["id"] == ids.office_term(member, "2030-2035")
    not_a_post = add(
        client, "office_term", {"post_id": pages.AC77, "person_id": who, "start_on": "2036-01-01"}
    )
    assert not_a_post.status_code == 400  # a seat named where a post belongs


@override_settings(**ON)
def test_a_party_position_holds_its_person(client: Client, loaded: None) -> None:
    person = add(
        client, "person", {"name.en": "Test Party Secretary", "name.ml": "ടെസ്റ്റ് സെക്രട്ടറി"}
    ).json()["data"]["id"]
    party = party_tpa()
    values = {
        "party_id": party,
        "person_id": person,
        "role.en": "State Secretary",
        "start_on": "2030-01-15",
    }
    response = add(client, "party_position", values)
    assert response.status_code == 201, response.json()
    position = response.json()["data"]["id"]
    assert position == ids.party_position(party, person, "state-secretary-2030")
    assert add(client, "party_position", values).status_code == 409
    found = client.get("/staff/v1/kinds/party_position/records?q=Secretary")
    assert position in [r["id"] for r in found.json()["data"]["records"]]
    held = send(client, "delete", url(person), {"reason": REASON})
    assert held.status_code == 409
    assert held.json()["error"]["code"] == "still_used"
    corrected = send(
        client,
        "patch",
        url(position),
        {"values": {"role.en": "State Secretary (acting)"}, "reason": REASON},
    )
    assert corrected.status_code == 200
    assert send(client, "delete", url(position), {"reason": REASON}).status_code == 200
    gone = send(
        client, "delete", url(person), {"reason": REASON, "accept_warnings": ["hides_public_page"]}
    )
    assert gone.status_code == 200
    # Restored only while its person is live.
    back = send(client, "post", f"{url(position)}/restore", {"reason": REASON})
    assert back.status_code == 409
