"""Elections, contests, candidacies and House terms through the staff edit API: corrections
checked against each other, withdraw and restore (children first, parents named), what the
public API shows afterwards, and the election page row rebuilt from the claims."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.ingest.tests import collection_factory as factory
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

ELECTION = pages.ELECTION
CONTEST = ids.contest(ELECTION, pages.AC77)
CONTEST_PATH = f"contests/{CONTEST.replace('#', '%23')}"  # the ID holds a '#'
ELECTION_COLUMNS = (
    "entity_id, public_id, name, authority_code, election_type_code, election_year, "
    "poll_from, poll_to, count_on, fact_refs"
)


def without_affidavits() -> factory.Rows:
    """The page data with no affidavit, so the contest and its candidacies can be withdrawn
    (an affidavit is filed for a candidacy and holds it in place)."""
    data = pages.rows()
    for tab, tab_rows in data.items():
        data[tab] = [r for r in tab_rows if "AFF-0001" not in r.values()]
    data["Affidavits"] = []
    return data


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


@pytest.fixture
def bare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path, without_affidavits())
    pages.read_after_load(monkeypatch)


def public_ids(kind: str) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT public_id FROM entity WHERE entity_type_code = %s ORDER BY public_id", (kind,)
        )
        return [r[0] for r in cursor.fetchall()]


def candidacy_of(name: str) -> str:
    return ids.candidacy(CONTEST, person_id(name))


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def contest_page(client: Client) -> dict[str, Any]:
    data: dict[str, Any] = pages.get(client, CONTEST_PATH)["data"]
    return data


def ballot_names(client: Client) -> set[str]:
    return {c["name_on_ballot"]["value"] for c in contest_page(client)["candidates"]}


def election_rows() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {ELECTION_COLUMNS} FROM election_current ORDER BY entity_id"  # noqa: S608
        )
        return [tuple(r) for r in cursor.fetchall()]


def _refs(raw: Any) -> dict[str, Any]:
    refs = json.loads(raw) if isinstance(raw, str) else raw
    return {k: v for k, v in (refs or {}).items() if v is not None}


# ---------------------------------------------------------------- the election row


def test_rebuilding_an_election_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.load(tmp_path)
    loaded = election_rows()
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for row in loaded:
            Projector(ledger).rebuild(row[0])
    rebuilt = election_rows()
    assert loaded and len(loaded) == len(rebuilt)
    for before, after in zip(loaded, rebuilt, strict=True):
        assert before[:-1] == after[:-1], before[1]
        old, new = _refs(before[-1]), _refs(after[-1])
        assert {k: new.get(k) for k in old} == old


def test_an_election_with_no_claims_keeps_its_row() -> None:
    """The MP and MLA workbook writes an election's name and counting date with no claim: a
    rebuild must not blank them."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        public_id = "pap-election:eci/kl/2031-04/ac-test"
        entity_id = ledger.entity(public_id, "election", "kl")
        ledger.identity(
            "election",
            entity_id,
            {"state_code": "kl", "authority_code": "eci", "election_type_code": "ac_general"},
        )
        columns = {
            "name": {"en": "Test Workbook Election"},
            "authority_code": "eci",
            "election_type_code": "ac_general",
            "election_year": 2031,
            "count_on": date(2031, 5, 4),
        }
        ledger.upsert_current("election_current", entity_id, public_id, "kl", columns, {})
        before = [r for r in election_rows() if r[1] == public_id]
        Projector(ledger).rebuild(entity_id)
        after = [r for r in election_rows() if r[1] == public_id]
    assert before == after
    assert after[0][2] in ({"en": "Test Workbook Election"}, '{"en": "Test Workbook Election"}')


# ---------------------------------------------------------------- elections


@override_settings(**ON)
def test_correct_an_election(client: Client, loaded: None) -> None:
    response = edit(client, ELECTION, {"name.en": "Test Assembly General Election 2031"})
    assert response.status_code == 200, response.content
    page = pages.get(client, f"elections/{ELECTION}")["data"]
    assert page["name"]["en"] == "Test Assembly General Election 2031"
    refused = edit(client, ELECTION, {"count_on": "2031-04-01"})
    assert refused.status_code == 422 and "count_on" in problems(refused)
    moved = edit(client, ELECTION, {"poll_on": "2031-04-10", "count_on": "2031-05-05"})
    assert moved.status_code == 200, moved.content
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT poll_from, poll_to, count_on, election_year FROM election_current "
            "WHERE public_id = %s",
            (ELECTION,),
        )
        assert cursor.fetchone() == (date(2031, 4, 10), date(2031, 4, 10), date(2031, 5, 5), 2031)
    assert edit(client, ELECTION, {"name.en": None}).status_code == 400  # required


@override_settings(**ON)
def test_an_election_with_contests_cannot_be_withdrawn(client: Client, loaded: None) -> None:
    response = withdraw(client, ELECTION, cascade=True)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "still_used"
    assert CONTEST in {u["id"] for u in error["details"]["used_by"]}


# ---------------------------------------------------------------- contests


@override_settings(**ON)
def test_correct_contest_figures(client: Client, loaded: None) -> None:
    response = edit(client, CONTEST, {"electors": 1200, "total_votes_polled": 612})
    assert response.status_code == 200, response.content
    page = contest_page(client)
    assert page["electors"]["value"] == 1200 and page["votes_polled"]["value"] == 612
    assert page["electors"]["verified"] is False
    more_than_electors = edit(client, CONTEST, {"total_votes_polled": 1300})
    assert more_than_electors.status_code == 422
    assert "total_votes_polled" in problems(more_than_electors)
    nota = edit(client, CONTEST, {"nota_votes": 700})
    assert nota.status_code == 422 and "nota_votes" in problems(nota)
    valid = edit(client, CONTEST, {"valid_votes": 10_000_000})
    assert valid.status_code == 422 and "valid_votes" in problems(valid)
    for wrong in ("35 lakh", -1, 12.5, True):
        assert edit(client, CONTEST, {"electors": wrong}).status_code == 400, wrong


@override_settings(**ON)
def test_withdraw_a_contest_with_its_candidates(client: Client, bare: None) -> None:
    one, two = candidacy_of("Test Candidate One"), candidacy_of("Test Candidate Two")
    alone = withdraw(client, CONTEST)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    assert set(alone.json()["error"]["details"]["children"]) == {one, two}
    gone = withdraw(client, CONTEST, cascade=True)
    assert gone.status_code == 200, gone.content
    assert set(gone.json()["data"]["also"]) == {one, two}
    assert pages.get(client, "contests")["data"] == []
    assert client.get(f"/api/v1/{CONTEST_PATH}").status_code == 404
    assert pages.get(client, f"elections/{ELECTION}")["data"]["contests"] == []
    pid = person_id("Test Candidate One")
    assert pages.get(client, f"people/{pid}")["data"]["elections"] == []
    # A candidacy comes back only after its contest.
    early = restore(client, one)
    assert early.status_code == 409
    assert early.json()["error"]["details"]["withdrawn_parents"] == [CONTEST]
    assert restore(client, CONTEST).status_code == 200
    assert contest_page(client)["candidates"] == []
    assert restore(client, one).status_code == 200
    assert ballot_names(client) == {"Test Candidate One"}
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_an_affidavit_holds_its_candidacy(client: Client, loaded: None) -> None:
    response = withdraw(client, CONTEST, cascade=True)
    assert response.status_code == 409
    used = response.json()["error"]["details"]["used_by"]
    assert [u["kind"] for u in used] == ["affidavit"]


# ---------------------------------------------------------------- candidacies


@override_settings(**ON)
def test_correct_a_candidacy(client: Client, loaded: None) -> None:
    two = candidacy_of("Test Candidate Two")
    response = edit(client, two, {"votes_postal": 6, "votes_total": 296, "symbol.en": "Lamp"})
    assert response.status_code == 200, response.content
    [row] = [c for c in contest_page(client)["candidates"] if c["candidacy_id"] == two]
    assert row["postal_votes"]["value"] == 6 and row["votes"]["value"] == 296
    one = candidacy_of("Test Candidate One")
    mismatch = edit(client, one, {"votes_postal": 9})
    assert mismatch.status_code == 422 and "votes_total" in problems(mismatch)
    party = edit(client, one, {"party_id": "independent"})
    assert party.status_code == 200, party.content
    [row] = [c for c in contest_page(client)["candidates"] if c["candidacy_id"] == one]
    assert row["party"]["value"] == {"id": None, "independent": True}
    for field, wrong in (("result", "elected"), ("category", "obc"), ("honorific", "Mr")):
        assert edit(client, one, {field: wrong}).status_code == 400, field


@override_settings(**ON)
def test_withdraw_and_restore_a_candidacy(client: Client, bare: None) -> None:
    two = candidacy_of("Test Candidate Two")
    assert withdraw(client, two).status_code == 200
    assert ballot_names(client) == {"Test Candidate One"}
    # The person stays: someone who stood once is still a person.
    pid = person_id("Test Candidate Two")
    assert pages.get(client, f"people/{pid}")["data"]["elections"] == []
    assert restore(client, two).status_code == 200
    assert ballot_names(client) == {"Test Candidate One", "Test Candidate Two"}


# ---------------------------------------------------------------- House terms


@override_settings(**ON)
def test_correct_a_house_term(client: Client, loaded: None) -> None:
    [term] = public_ids("legislature_term")
    response = edit(client, term, {"seat_count": 140, "election_id": ELECTION})
    assert response.status_code == 200, response.content
    backwards = edit(client, term, {"end_on": "2030-01-01"})
    assert backwards.status_code == 422 and "end_on" in problems(backwards)
    unknown = edit(client, term, {"election_id": "pap-election:eci/kl/1900-01/none"})
    assert unknown.status_code == 400 and "election_id" in problems(unknown)
    wrong_kind = edit(client, term, {"ruling_front_id": "pap-party:in/tpa"})
    assert wrong_kind.status_code == 400 and "ruling_front_id" in problems(wrong_kind)


@override_settings(**ON)
def test_a_house_term_with_members_cannot_be_withdrawn(client: Client, loaded: None) -> None:
    [term] = public_ids("legislature_term")
    response = withdraw(client, term)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "still_used"


# ---------------------------------------------------------------- finding records


@override_settings(**ON)
def test_find_election_records(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [r["id"] for r in response.json()["data"]["records"]]

    assert found("election", "test assembly") == [ELECTION]
    assert found("contest", "testac") == [CONTEST]
    assert found("candidacy", "candidate two") == [candidacy_of("Test Candidate Two")]
    assert found("legislature_term", "state_assembly") == public_ids("legislature_term")
