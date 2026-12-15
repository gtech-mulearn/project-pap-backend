"""GET /observations on a workbook loaded through the v2 collection loader."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.test import Client

from pap.api.tests import pages

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    report = pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    return report


def test_observations_of_a_place_include_its_wards_and_works(client: Client, loaded: str) -> None:
    rows = pages.get(client, "observations", place=pages.BODY)["data"]
    assert [r["kind"] for r in rows] == ["work_site_check", "ward_sabha_visit"]  # newest first
    visit = rows[1]
    assert visit["ward"]["id"] == pages.WARD3
    assert visit["observation"]["value"] == {"en": "Ward sabha held; drinking water discussed"}


def test_observation_filters(client: Client, loaded: str) -> None:
    visits = pages.get(client, "observations", place=pages.WARD3, kind="ward_sabha_visit")
    assert visits["meta"]["total"] == 1
    work_id = pages.get(client, "works", place=pages.AC77)["data"][0]["id"]
    checks = pages.get(client, "observations", work=work_id)["data"]
    assert [c["kind"] for c in checks] == ["work_site_check"]
    pages.get(client, "observations", status=400)
    pages.get(client, "observations", status=400, place=pages.BODY, kind="gossip")
    pages.get(client, "observations", status=404, work="pap-work:none")
