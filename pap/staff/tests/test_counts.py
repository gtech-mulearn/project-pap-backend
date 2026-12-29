"""The tab counts in one answer, and the faster counting queries (issue #104)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.test_edits import ON, REASON, bare_person, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def ok(response: Any) -> Any:
    assert response.status_code == 200, response.content
    return response.json()["data"]


def mixed_records(client: Client) -> tuple[str, str]:
    """One verified person with a value corrected since, one withdrawn, one never checked."""
    one = person_id("Test Candidate One")
    ok(send(client, "post", url(one, "/verify"), {"reason": REASON}))
    changed = {
        "values": {"honorific": "Adv."},
        "reason": REASON,
        "accept_warnings": ["changes_verified"],
    }
    ok(send(client, "patch", url(one), changed))
    gone = bare_person("Test Withdrawn Person")
    accepted = {"reason": REASON, "accept_warnings": ["hides_public_page"]}
    ok(send(client, "delete", url(gone), accepted))
    bare_person("Test Bare Person")
    return one, gone


@override_settings(**ON)
def test_people_counts_equal_the_filtered_lists(client: Client, loaded: None) -> None:
    mixed_records(client)
    tabs = {
        "all": {},
        "incomplete": {"complete": "false"},
        "name_ml_missing": {"missing": "name_ml"},
        "unpublished": {"published": "false"},
        "needs_checking": {"needs_checking": "true"},
    }
    for shared in ({}, {"q": "test"}, {"withdrawn": "false"}, {"withdrawn": "true"}, {"q": "zzz"}):
        counts = ok(client.get("/staff/v1/people", {**shared, "page_size": "1"}))["counts"]
        assert set(counts) == set(tabs)
        for tab, wanted in tabs.items():
            found = ok(client.get("/staff/v1/people", {**shared, **wanted, "page_size": "1"}))
            assert found["total"] == counts[tab], (shared, tab)
            assert found["counts"] == counts, "the open tab does not change the counts"


@override_settings(**ON)
@pytest.mark.parametrize("kind", ["person", "office_term", "post", "loan"])
def test_kind_counts_equal_the_filtered_lists(client: Client, loaded: None, kind: str) -> None:
    mixed_records(client)
    path = f"/staff/v1/kinds/{kind}/records"
    tabs = {
        "all": {},
        "live": {"withdrawn": "false"},
        "withdrawn": {"withdrawn": "true"},
        "unverified": {"withdrawn": "false", "unverified": "true"},
        "verified": {"withdrawn": "false", "unverified": "false"},
    }
    counts = ok(client.get(path))["counts"]
    assert set(counts) == set(tabs)
    for tab, wanted in tabs.items():
        found = ok(client.get(path, wanted))
        assert (found["total"], found["counts"]) == (counts[tab], counts), tab


@override_settings(**ON)
def test_the_verification_bar_adds_up_the_records_themselves(client: Client, loaded: None) -> None:
    """The one-pass query against the record rows: verified, corrected and withdrawn."""
    one, gone = mixed_records(client)
    rows = {r["id"]: r for r in ok(client.get("/staff/v1/people", {"page_size": "200"}))["rows"]}
    page = ok(client.get(f"/staff/v1/people/{one}"))
    family = [page["record"]] + [
        row
        for s in page["sections"]
        if s["kind"] in ("person_link", "office_term", "candidacy", "party_position")
        for row in s["rows"]
        if not row["withdrawn"]
    ]
    for state in ("verified", "not_verified"):
        added = sum(row["verification"][state] for row in family)
        assert rows[one]["family_verification"][state] == added > 0
    # The values of a withdrawn person are not waiting for anyone.
    bar = rows[gone]["family_verification"]
    assert (bar["verified"], bar["not_verified"]) == (0, 0)


@override_settings(**ON)
def test_the_dashboard_agrees_with_the_tables(client: Client, loaded: None) -> None:
    mixed_records(client)
    sections = ok(client.get("/staff/v1/overview"))["sections"]
    kinds = {k["kind"]: k for s in sections for k in s["kinds"]}
    for kind in ("person", "office_term", "post"):
        table = ok(client.get(f"/staff/v1/kinds/{kind}/records", {"page_size": "200"}))
        assert table["pages"] == 1
        checked = sum(row["verification"]["verified"] for row in table["rows"])
        waiting = sum(row["verification"]["not_verified"] for row in table["rows"])
        assert (kinds[kind]["verified_values"], kinds[kind]["unverified_values"]) == (
            checked,
            waiting,
        )
        assert kinds[kind]["withdrawn"] == table["counts"]["withdrawn"]
    # A state with no records counts nothing.
    empty = ok(client.get("/staff/v1/overview", {"state": "ga"}))["totals"]
    assert (empty["verified_values"], empty["unverified_values"]) == (0, 0)
