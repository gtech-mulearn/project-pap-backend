"""Manifesto endpoints, on a workbook loaded through the v2 collection loader."""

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


def test_manifesto_list(client: Client, loaded: str) -> None:
    body = pages.get(client, "manifestos")
    assert body["meta"]["total"] == 1
    card = body["data"][0]
    assert card["title"]["value"] == {"en": "Test Party Alpha manifesto 2031"}
    assert card["issuer"]["name"] == {"en": "TPA"}
    assert card["issuer"]["kind"] == "party"
    assert card["election"]["id"] == pages.ELECTION
    assert card["scope"] is None
    assert card["issued_on"]["value"] == "2031-03-01"
    assert card["page_count"]["value"] == 10
    assert card["promise_count"] == 2
    assert sum(card["status_counts"].values()) == 2
    assert card["source"]["title"] == {"en": "Test Party Alpha manifesto"}


def test_manifesto_filters(client: Client, loaded: str) -> None:
    issuer = pages.get(client, "manifestos")["data"][0]["issuer"]["id"]
    assert pages.get(client, "manifestos", issuer=issuer)["meta"]["total"] == 1
    assert pages.get(client, "manifestos", issuer="pap-party:none")["meta"]["total"] == 0
    assert pages.get(client, "manifestos", election=pages.ELECTION)["meta"]["total"] == 1
    # PROM-0001 applies to AC 77, so the manifesto shows on that place's page.
    assert pages.get(client, "manifestos", place=pages.AC77)["meta"]["total"] == 1
    assert pages.get(client, "manifestos", place=pages.BODY)["meta"]["total"] == 0
    pages.get(client, "manifestos", status=404, place="ocd-division/country:in/state:kl/ac:0")


def test_manifesto_page(client: Client, loaded: str) -> None:
    manifesto_id = pages.get(client, "manifestos")["data"][0]["id"]
    data = pages.get(client, f"manifestos/{quote(manifesto_id, safe='')}")["data"]
    assert data["id"] == manifesto_id
    assert [t["code"] for t in data["topics"]] == ["environment", "housing"]
    assert all(t["count"] == 1 for t in data["topics"])
    assert data["check"]["unverified_fact_count"] >= 1
    promises = pages.get(client, "promises", manifesto=manifesto_id)["data"]
    assert len(promises) == 2
    pages.get(client, "manifestos/pap-manifesto:none", status=404)
