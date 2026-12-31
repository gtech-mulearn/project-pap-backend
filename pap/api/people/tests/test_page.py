"""Person page extras on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from pap.api.elections import helpers as elections
from pap.api.people.holdings import current_holding_rows
from pap.api.tests import pages

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    report = pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    return report


def _people(client: Client, name: str) -> list[dict[str, Any]]:
    """Every person page for the name (rows without a father's name are never merged)."""
    hits = pages.get(client, "search", q=name, type="person")["data"]
    ids = sorted({h["id"] for h in hits if h["name"].get("en") == name})
    return [pages.get(client, f"people/{i}")["data"] for i in ids]


def test_profile_links_and_sources(client: Client, loaded: str) -> None:
    [person] = _people(client, "Test Candidate One")
    [link] = person["links"]
    assert link["kind"] == "wikipedia"
    assert link["url"]["value"].endswith("/wiki/one")
    titles = {s["title"]["en"] for s in person["sources"]}
    assert {"Members of the Test Assembly", "Affidavit, Test Candidate One"} <= titles
    assert all(s["id"] for s in person["sources"])


def test_committee_roles_name_their_committee(client: Client, loaded: str) -> None:
    [person] = [
        p
        for p in _people(client, "Test Councillor Three")
        if any(o["role"].startswith("standing_committee_") for o in p["offices"])
    ]
    roles = {o["role"]: o for o in person["offices"]}
    chair = roles["standing_committee_chairperson"]
    assert chair["committee"] == "works"  # a code; the site shows its label
    assert chair["start_on"]["value"] == "2026-01-05"
    assert all(o["committee"] is None for r, o in roles.items() if not r.startswith("standing"))


def test_the_page_works_out_each_part_once(
    client: Client, loaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Frontend issue #227: the election results were worked out four times for one page, and
    the page ran about 145 queries."""
    mla = pages.get(client, "people", level="mla")["data"][0]["person"]["id"]
    times = []
    work_out = elections.contest_results

    def counted(*args: Any, **kwargs: Any) -> Any:
        times.append(1)
        return work_out(*args, **kwargs)

    for module in ("people", "declarations"):
        monkeypatch.setattr(f"pap.api.{module}.helpers.contest_results", counted)
    with CaptureQueriesContext(connection) as seen:
        person = pages.get(client, f"people/{mla}")["data"]
    # The page has all the parts that need the results.
    assert person["elections"] and person["manifestos"] and person["affidavits"]
    assert len(times) == 1
    # A few more is fine when a field is added; a jump means something is read twice again.
    assert len(seen) <= 95, len(seen)


def test_the_list_works_out_the_current_terms_once() -> None:
    """Issue #227: the ranking of every post's terms ran twice in one question."""
    sql = str(current_holding_rows().query)
    assert sql.count("RANK() OVER") == 1
