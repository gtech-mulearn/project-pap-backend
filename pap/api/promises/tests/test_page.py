"""The promise page on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest
from django.test import Client

from pap.api.tests import pages

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    report = pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    return report


def _homes(client: Client) -> dict:  # type: ignore[type-arg]
    rows = pages.get(client, "promises")["data"]
    return next(r for r in rows if r["text"]["value"] == {"en": "Build 500 homes"})


def test_a_quantified_promise_shows_its_documented_progress(client: Client, loaded: str) -> None:
    row = _homes(client)
    assert row["status"] == "in_progress"  # 120 of 500: never completed below the target
    assert row["progress"] == {
        "documented_quantity": 120,
        "target_quantity": 500,
        "unit": "homes",
        "share": 0.24,
    }


def test_promise_page(client: Client, loaded: str) -> None:
    data = pages.get(client, f"promises/{quote(_homes(client)['id'], safe='')}")["data"]
    assert data["manifesto"]["title"] == {"en": "Test Party Alpha manifesto 2031"}
    assert data["manifesto_page"] == 2
    assert [p["id"] for p in data["places"]] == [pages.AC77]

    [item] = data["timeline"]
    assert item["kind"] == "progress_report"
    assert item["event_on"]["value"] == "2031-06-30"
    assert item["documented_quantity"]["value"] == 120
    assert item["work"]["status_code"]
    assert item["source"]["title"] == {"en": "Progress report, quarter to Jun 2031"}

    # The government's statement sits beside the documented status, never inside it.
    [said] = data["government_statements"]
    assert said["statement"]["value"] == {"en": "300 homes handed over"}
    assert said["stated_figure"]["value"] == 300
    assert said["issued_by"]["value"] == {"en": "Test Housing Department"}
    assert data["status"] == "in_progress"
    assert data["check"]["unverified_fact_count"] >= 1


def test_a_promise_without_links_has_an_empty_page(client: Client, loaded: str) -> None:
    rows = pages.get(client, "promises")["data"]
    river = next(r for r in rows if r["text"]["value"] == {"en": "Clean the river"})
    data = pages.get(client, f"promises/{quote(river['id'], safe='')}")["data"]
    assert data["status"] == "no_record"
    assert data["progress"] is None
    assert data["timeline"] == []
    assert data["government_statements"] == []
    assert data["places"] == []
