"""Links made by context and the records a save suggests next (note N50, A33): a record added
on its parent's page gets the parent from the address; a won candidacy offers its office term;
a general election offers a contest for every seat; wards are added as a range."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.staff.tests.test_edits import ON, REASON, person_id, send
from pap.staff.tests.test_new_elections import BYE, by_election, loaded  # noqa: F401
from pap.staff.tests.test_new_places import SOURCE, add

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def on_page(parent: str, kind: str) -> str:
    return f"/staff/v1/records/{quote(parent, safe='')}/add/{kind}"


@override_settings(**ON)
def test_a_record_added_on_its_parents_page(client: Client, loaded: None) -> None:  # noqa: F811
    who = person_id("Test Candidate One")
    values = {"link_kind_code": "official_website", "url": "https://example.org/tc1-site"}
    body = {
        "values": values,
        "reason": REASON,
        "source": SOURCE,
    }
    made = send(client, "post", on_page(who, "person_link"), body)
    assert made.status_code == 201, made.json()
    link = made.json()["data"]["id"]
    section = client.get(
        f"/staff/v1/records/{quote(who, safe='')}/sections", {"only": "person_link"}
    ).json()["data"]["sections"][0]
    assert link in [row["id"] for row in section["rows"]]  # linked to the page's person
    other = person_id("Test Candidate Two")
    wrong = send(
        client,
        "post",
        on_page(who, "person_link"),
        {**body, "values": {**values, "person_id": other, "url": "https://example.org/b"}},
    )
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "wrong_parent"
    nowhere = send(client, "post", on_page(who, "contest"), body)
    assert nowhere.status_code == 400


@override_settings(**ON)
def test_a_won_candidacy_offers_its_office_term(client: Client, loaded: None) -> None:  # noqa: F811
    assert by_election(client).status_code == 201
    contest = send(
        client,
        "post",
        on_page(BYE, "contest"),
        {"values": {"seat_id": pages.AC77}, "reason": REASON, "source": SOURCE},
    ).json()["data"]["id"]
    who = person_id("Test Candidate Two")
    won = send(
        client,
        "post",
        on_page(who, "candidacy"),
        {
            "values": {"contest_id": contest, "party_id": "independent", "result": "won"},
            "reason": REASON,
            "source": SOURCE,
        },
    )
    assert won.status_code == 201, won.json()
    [offer] = won.json()["data"]["next"]
    assert offer["action"] == "add_office_term" and offer["method"] == "POST"
    values = offer["body"]["values"]
    assert values["person_id"] == who and values["post_id"] == ids.post(pages.AC77, "mla")
    assert values["start_kind_code"] == "by_election" and values["start_on"] == "2033-02-13"
    assert offer["body"]["source"]["id"]  # the candidacy's own source, as the default
    assert offer["path"].endswith("/add/office_term")


@override_settings(**ON)
def test_contests_for_every_seat_and_a_range_of_wards(client: Client, loaded: None) -> None:  # noqa: F811
    general = add(
        client,
        "election",
        {
            "authority_code": "eci",
            "election_type_code": "ac_general",
            "name.en": "Kerala Assembly 2036",
            "poll_on": "2036-04-06",
        },
    )
    assert general.status_code == 201, general.json()
    data = general.json()["data"]
    [offer] = data["next"]
    assert offer["action"] == "add_contests_for_all_seats"
    path = offer["path"]
    body = {"source": SOURCE, "reason": REASON}
    preview = send(client, "post", path, body, check="1").json()["data"]
    assert preview["saved"] is False and len(preview["added"]) >= 1
    done = send(client, "post", path, body).json()["data"]
    assert len(done["added"]) == len(preview["added"])
    again = send(client, "post", path, body).json()["data"]
    assert again["added"] == [] and len(again["already_there"]) == len(done["added"])

    wards = f"/staff/v1/records/{quote(pages.BODY, safe='')}/wards/range"
    made = send(client, "post", wards, {"from": 40, "to": 42, "delimitation_year": 2025, **body})
    assert made.status_code == 200, made.json()
    assert [w["id"] for w in made.json()["data"]["added"]] == [
        ids.ward(pages.BODY, 2025, n) for n in (40, 41, 42)
    ]
    assert (
        send(client, "post", wards, {"to": 9999, "delimitation_year": 2025, **body}).status_code
        == 400
    )


@override_settings(**ON)
def test_contests_use_the_delimitation_of_the_day_in_batches(
    client: Client,
    loaded: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for number in (80, 81, 82):
        seat = {
            "seat_type_code": "ac",
            "eci_number": number,
            "delimitation_year": 2033,
            "name.en": f"Newac {number}",
        }
        assert add(client, "constituency", seat).status_code == 201

    def election(year: int) -> str:
        values = {
            "authority_code": "eci",
            "election_type_code": "ac_general",
            "name.en": f"Kerala Assembly {year}",
            "poll_on": f"{year}-04-06",
        }
        made = add(client, "election", values)
        assert made.status_code == 201, made.json()
        return str(made.json()["data"]["id"])

    monkeypatch.setattr("pap.staff.context.MAX_BULK", 2)
    body = {"source": SOURCE, "reason": REASON}
    path = f"/staff/v1/records/{quote(election(2036), safe='')}/contests/all-seats"
    first = send(client, "post", path, body).json()["data"]
    assert (len(first["added"]), first["remaining"]) == (2, 1)
    second = send(client, "post", path, body).json()["data"]
    assert (len(second["added"]), second["remaining"]) == (1, 0)
    assert len(second["already_there"]) == 2
    assert all("delimitation:2033" in c["id"] for c in first["added"] + second["added"])

    earlier = f"/staff/v1/records/{quote(election(2032), safe='')}/contests/all-seats"
    old = send(client, "post", earlier, body).json()["data"]
    assert old["added"] and all("delimitation:2008" in c["id"] for c in old["added"])
