"""Person merges through the staff edit API (rule 3: one record per real person).

A merge retires one person ID and points it at the person kept; nothing is rewritten. The
retired person's page goes, their office terms show the person kept, and the public pages
read their candidacies as the kept person's. A reversal is one more log row and brings the
retired person back. The loaders' match queue is resolved the same way.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.elections.helpers import contest_results, contest_rows
from pap.api.people.helpers import elections_of, get_person
from pap.api.tests import pages
from pap.ingest import ids
from pap.staff.tests.test_edits import (
    ON,
    REASON,
    bare_person,
    no_chain_problems,
    person_id,
    send,
    url,
)
from pap.staff.tests.test_new_places import add

pytestmark = [pytest.mark.db, pytest.mark.django_db]

MLA_POST = ids.post(pages.AC77, "mla")


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def one(sql: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def merge(client: Client, old: str, kept: str, **query: str) -> Any:
    body = {"from_person_id": old, "into_person_id": kept, "reason": REASON}
    return send(client, "post", "/staff/v1/merges", body, **query)


def reverse(client: Client, merge_id: str) -> Any:
    return send(client, "post", f"/staff/v1/merges/{merge_id}/reverse", {"reason": REASON})


def page_row(public_id: str) -> Any:
    return one("SELECT 1 FROM person_current WHERE public_id = %s", public_id)


def entity(public_id: str) -> UUID:
    return UUID(str(one("SELECT id FROM entity WHERE public_id = %s", public_id)[0]))


def contest_people() -> set[str]:
    rows = contest_results(list(contest_rows()), with_candidates=True)
    return {c.person.public_id for r in rows for c in r.candidates or [] if c.person}


@override_settings(**ON)
def test_merge_folds_a_duplicate_into_the_person_kept(client: Client, loaded: None) -> None:
    two = person_id("Test Candidate Two")
    three = person_id("Test Councillor Three")
    # Checking only changes nothing.
    preview = merge(client, two, three, check="1")
    assert preview.status_code == 200, preview.json()
    assert preview.json()["data"]["saved"] is False
    assert page_row(two) is not None
    assert one("SELECT count(*) FROM person_redirect")[0] == 0

    response = merge(client, two, three)
    assert response.status_code == 201, response.json()
    merge_id = response.json()["data"]["merge_id"]
    assert response.json()["data"]["from"] == two
    assert one(
        "SELECT target_person_id FROM person_redirect WHERE retired_person_id = %s", entity(two)
    )[0] == entity(three)
    # The retired person's page goes; their ID answers with the person kept.
    assert page_row(two) is None
    assert get_person(two).public_id == three
    found = client.get(f"/api/v1/people/{two}")
    assert found.status_code == 200
    assert found.json()["data"]["id"] == three
    # The candidacy Two stood in now reads as Three's.
    kept = get_person(three)
    assert [e.candidate.person_id for e in elections_of(kept)] == [entity(three)]
    assert three in contest_people() and two not in contest_people()
    # The merge is logged with its reason.
    listed = client.get(f"/staff/v1/merges?person={three}").json()["data"]["merges"]
    assert [(m["action"], m["from"], m["into"]) for m in listed] == [("merge", two, three)]
    assert listed[0]["reason"] == {"en": REASON}
    no_chain_problems()

    undone = reverse(client, merge_id)
    assert undone.status_code == 200, undone.json()
    assert undone.json()["data"]["reversed"] is True
    assert page_row(two) is not None
    assert one("SELECT count(*) FROM person_redirect")[0] == 0
    assert elections_of(get_person(three)) == []
    assert two in contest_people()
    again = reverse(client, merge_id)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "already_reversed"
    listed = client.get(f"/staff/v1/merges?person={two}").json()["data"]["merges"]
    assert [m["action"] for m in listed] == ["reverse", "merge"]
    assert listed[0]["reverses"] == merge_id


@override_settings(**ON)
def test_a_merged_persons_office_terms_show_the_person_kept(client: Client, loaded: None) -> None:
    house = add(
        client, "legislature_term", {"body_code": "state_assembly", "start_on": "2036-05-10"}
    ).json()["data"]["id"]
    closed = send(
        client,
        "patch",
        url(f"pap-term:{pages.AC77}#mla@2031"),
        {"values": {"end_on": "2036-05-04", "end_kind_code": "term_end"}, "reason": REASON},
    )
    assert closed.status_code == 200, closed.json()
    duplicate = bare_person("Test Councillor Three")
    term = add(
        client,
        "office_term",
        {
            "post_id": MLA_POST,
            "legislature_term_id": house,
            "person_id": duplicate,
            "party_id": "independent",
            "start_on": "2036-05-20",
            "start_kind_code": "elected",
        },
    )
    assert term.status_code == 201, term.json()
    term_id = term.json()["data"]["id"]
    three = person_id("Test Councillor Three")  # the loaded one sorts first
    assert three != duplicate

    def holder() -> UUID:
        return UUID(
            str(one("SELECT person_id FROM office_term_current WHERE public_id = %s", term_id)[0])
        )

    assert holder() == entity(duplicate)
    done = merge(client, duplicate, three)
    assert done.status_code == 201, done.json()
    assert holder() == entity(three)
    assert page_row(duplicate) is None
    reverse(client, done.json()["data"]["merge_id"])
    assert holder() == entity(duplicate)
    no_chain_problems()


@override_settings(**ON)
def test_merges_that_cannot_be_one_person_are_refused(client: Client, loaded: None) -> None:
    first = person_id("Test Candidate One")
    two = person_id("Test Candidate Two")
    three = person_id("Test Councillor Three")
    assert merge(client, two, two).status_code == 400
    # Both stood in one contest.
    clash = merge(client, first, two)
    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "would_clash"
    assert "both stood in" in clash.json()["error"]["details"]["clashes"][0]
    # Not a person.
    assert merge(client, pages.AC77, three).status_code == 400
    missing = merge(client, "pap-person:no-such-person", three)
    assert missing.status_code == 404
    # A merged person is merged once, and nobody is merged into them.
    spare = bare_person("Test Spare Person")
    assert merge(client, spare, three).status_code == 201
    twice = merge(client, spare, first)
    assert twice.status_code == 409
    assert twice.json()["error"]["code"] == "already_merged"
    assert twice.json()["error"]["details"]["merged_into"] == three
    into_retired = merge(client, two, spare)
    assert into_retired.status_code == 409
    assert into_retired.json()["error"]["details"]["field"] == "into_person_id"
    # Merging the person kept carries the earlier merge along, to the end of the chain.
    chained = merge(client, three, two)
    assert chained.status_code == 201, chained.json()
    targets = {
        str(a): str(b)
        for a, b in _all("SELECT retired_person_id, target_person_id FROM person_redirect")
    }
    assert targets == {str(entity(spare)): str(entity(two)), str(entity(three)): str(entity(two))}
    # A withdrawn person is restored before a merge.
    gone = bare_person("Test Gone Person")
    assert (
        send(
            client,
            "delete",
            url(gone),
            {"reason": REASON, "accept_warnings": ["hides_public_page"]},
        ).status_code
        == 200
    )
    withdrawn = merge(client, gone, two)
    assert withdrawn.status_code == 409
    assert withdrawn.json()["error"]["code"] == "withdrawn"
    # A reason is needed.
    no_reason = send(
        client, "post", "/staff/v1/merges", {"from_person_id": first, "into_person_id": gone}
    )
    assert no_reason.status_code == 400
    no_chain_problems()


def _all(sql: str, *params: Any) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return list(cursor.fetchall())


def _queue_item(added: str, *earlier: str) -> str:
    """A match the loader could not decide: the person it added, then the ones recorded."""
    row = one("SELECT id FROM import_row ORDER BY id LIMIT 1")
    assert row is not None, "the test load keeps its import rows"
    people = [entity(added), *(entity(p) for p in earlier)]
    return str(
        one(
            "INSERT INTO merge_queue_item (import_row_id, candidate_person_ids, "
            "match_signal_codes, workflow_state_code) VALUES (%s, %s, %s, 'open') RETURNING id",
            row[0],
            people,
            ["same_name"],
        )[0]
    )


def resolve(client: Client, item: str, body: dict[str, Any]) -> Any:
    return send(client, "post", f"/staff/v1/merge-queue/{item}/resolve", {"reason": REASON, **body})


@override_settings(**ON)
def test_the_loaders_match_queue_is_resolved(client: Client, loaded: None) -> None:
    three = person_id("Test Councillor Three")
    added = bare_person("Test Councillor Three")
    other = bare_person("Test Other Person")
    matched = _queue_item(added, three)
    apart = _queue_item(other, three)
    wrong = _queue_item(three, added)

    def open_items() -> dict[str, Any]:
        items = client.get("/staff/v1/merge-queue").json()["data"]["items"]
        return {i["id"]: i for i in items if i["id"] in (matched, apart, wrong)}

    listed = open_items()
    assert set(listed) == {matched, apart, wrong}
    assert [p["id"] for p in listed[matched]["people"]] == [added, three]

    not_offered = resolve(client, matched, {"resolution": "match_existing", "person_id": other})
    assert not_offered.status_code == 400
    assert resolve(client, matched, {"resolution": "guess"}).status_code == 400
    done = resolve(client, matched, {"resolution": "match_existing", "person_id": three})
    assert done.status_code == 200, done.json()
    assert done.json()["data"]["merge"]["into"] == three
    assert page_row(added) is None
    state = one(
        "SELECT workflow_state_code, resolution_code, resolved_person_id, resolved_by_user_id "
        "FROM merge_queue_item WHERE id = %s",
        matched,
    )
    assert state[:3] == ("resolved", "match_existing", entity(three))
    assert state[3] is not None
    assert one(
        "SELECT merge_queue_item_id FROM merge_log WHERE from_person_id = %s", entity(added)
    )[0] == UUID(matched)
    again = resolve(client, matched, {"resolution": "reject"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "resolved"

    named = resolve(client, apart, {"resolution": "mint_new", "person_id": three})
    assert named.status_code == 400
    kept_apart = resolve(client, apart, {"resolution": "mint_new"})
    assert kept_apart.status_code == 200, kept_apart.json()
    assert page_row(other) is not None
    assert one("SELECT resolved_person_id FROM merge_queue_item WHERE id = %s", apart)[0] == (
        entity(other)
    )
    rejected = resolve(client, wrong, {"resolution": "reject"})
    assert rejected.status_code == 200, rejected.json()
    assert one("SELECT resolved_person_id FROM merge_queue_item WHERE id = %s", wrong)[0] is None
    assert open_items() == {}
    assert client.get(f"/staff/v1/merge-queue/{matched}").status_code in (404, 405)


@override_settings(**ON)
def test_a_withdrawn_candidacy_does_not_stop_a_merge(client: Client, loaded: None) -> None:
    one_, two = person_id("Test Candidate One"), person_id("Test Candidate Two")
    assert merge(client, two, one_).json()["error"]["code"] == "would_clash"
    wrong = one(
        "SELECT e.public_id FROM candidacy c JOIN entity e ON e.id = c.id WHERE c.person_id = %s",
        entity(two),
    )[0]
    gone = send(client, "delete", url(wrong), {"reason": REASON, "cascade": True})
    assert gone.status_code == 200, gone.json()
    assert merge(client, two, one_).status_code == 201


@pytest.mark.parametrize(
    ("old_ends", "refused"),
    [
        ("2036-05-20", False),  # the day the next term begins
        ("2036-05-21", False),  # the outgoing House ends a day after the new one begins
        ("2036-05-22", True),
        (None, True),
    ],
)
@override_settings(**ON)
def test_a_re_elected_member_can_be_merged(
    client: Client, loaded: None, old_ends: str | None, refused: bool
) -> None:
    first, again = _two_terms_of_one_post(client)
    _show_dates(f"pap-term:{pages.AC77}#mla@2031", "2031-05-10", old_ends)
    for old, kept in ((first, again), (again, first)):  # whichever record is kept
        answer = merge(client, old, kept, check="1")
        assert answer.status_code == (409 if refused else 200), answer.json()
        if refused:
            assert answer.json()["error"]["code"] == "would_clash"


@override_settings(**ON)
def test_a_one_day_overlap_is_a_handover_only_when_one_term_follows_the_other(
    client: Client, loaded: None
) -> None:
    first, again = _two_terms_of_one_post(client)
    # The same first day, and a day in the middle of the other's term: two holders at once.
    for start, end in (("2036-05-20", "2036-05-21"), ("2036-06-01", "2036-06-02")):
        _show_dates(f"pap-term:{pages.AC77}#mla@2031", start, end)
        answer = merge(client, first, again)
        assert answer.status_code == 409, (start, answer.json())
        assert "both held one post" in answer.json()["error"]["details"]["clashes"][0]


def _show_dates(term: str, start: str, end: str | None) -> None:
    """Set the dates shown for a term. The console refuses overlapping terms; the sheet's
    loader accepts the dates its sources give, so they are set here directly."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE office_term_current SET start_on = %s, end_on = %s WHERE public_id = %s",
            (start, end, term),
        )
        assert cursor.rowcount == 1


def _two_terms_of_one_post(client: Client) -> tuple[str, str]:
    """One member recorded as two people: the 2031 term, and a term from 20 May 2036."""
    house = add(
        client, "legislature_term", {"body_code": "state_assembly", "start_on": "2036-05-10"}
    ).json()["data"]["id"]
    closed = send(
        client,
        "patch",
        url(f"pap-term:{pages.AC77}#mla@2031"),
        {"values": {"end_on": "2036-05-04", "end_kind_code": "term_end"}, "reason": REASON},
    )
    assert closed.status_code == 200, closed.json()
    again = bare_person("Test Member Again")
    term = add(
        client,
        "office_term",
        {
            "post_id": MLA_POST,
            "legislature_term_id": house,
            "person_id": again,
            "party_id": "independent",
            "start_on": "2036-05-20",
            "start_kind_code": "elected",
        },
    )
    assert term.status_code == 201, term.json()
    first = one(
        "SELECT e.public_id FROM office_term_current t JOIN entity e ON e.id = t.person_id "
        "WHERE t.public_id = %s",
        f"pap-term:{pages.AC77}#mla@2031",
    )[0]
    return first, again
