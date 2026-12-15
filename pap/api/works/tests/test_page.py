"""The work page on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path
from typing import Any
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


def _road(client: Client) -> dict[str, Any]:
    [row] = pages.get(client, "works", place=pages.AC77)["data"]
    data: dict[str, Any] = pages.get(client, f"works/{quote(row['id'], safe='')}")["data"]
    return data


def test_work_page_links_promises_and_documents(client: Client, loaded: str) -> None:
    data = _road(client)
    assert data["title"]["value"] == {"en": "Test road to the market"}
    assert [p["text"]["value"] for p in data["promises"]] == [{"en": "Build 500 homes"}]
    assert data["promises"][0]["status"] == "in_progress"
    first = data["paper_trail"][0]
    assert first["source_card"]["title"] == {"en": "Sanction order TST-1"}
    assert {c["title"]["en"] for c in data["sources"]} == {"Sanction order TST-1"}
    assert data["check"]["unverified_fact_count"] >= 1


def test_site_checks_sit_beside_the_official_record(client: Client, loaded: str) -> None:
    [seen] = _road(client)["site_checks"]
    assert seen["kind"] == "work_site_check"
    assert seen["source_kind"] == "our_observation"
    assert seen["observed_on"]["value"] == "2026-02-01"
    assert seen["work_done_pct"]["value"] == 40
    assert seen["observation"]["value"] == {"en": "Road base laid on half the length"}
    assert seen["sources"][0]["type"] == "other"
    assert "photo_files" not in seen  # not served until faces are blurred
