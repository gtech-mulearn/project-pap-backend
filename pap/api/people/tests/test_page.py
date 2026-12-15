"""Person page extras on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.test import Client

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
