"""Staff person pages (notes A1, A4, A8, A9, A17)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.test_edits import ON, bare_person, person_id

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def data(response: Any) -> Any:
    assert response.status_code == 200, response.content
    return response.json()["data"]


def row_of(table: dict[str, Any], label: str) -> dict[str, Any]:
    return next(row for row in table["rows"] if row["label"] == label)


@override_settings(**ON)
def test_the_people_table_has_bars_and_filters(client: Client, loaded: None) -> None:
    table = data(client.get("/staff/v1/people", {"page_size": 200}))
    one = row_of(table, "Test Candidate One")
    assert one["published"] is True
    bar = one["completeness"]
    assert bar["counted"] == 7 and 0 <= bar["filled"] <= 7
    assert bar["filled"] == 7 - len(bar["missing"])
    assert one["family_verification"]["not_verified"] >= one["verification"]["not_verified"]
    assert one["counts"]["office_terms"] >= 1

    bare = bare_person("Test Bare Person")
    missing = data(client.get("/staff/v1/people", {"missing": "name_ml", "page_size": 200}))
    assert bare in [row["id"] for row in missing["rows"]]
    assert all(row["malayalam_name_missing"] for row in missing["rows"])
    unpublished_bare = row_of(missing, "Test Bare Person")
    assert {m["item"] for m in unpublished_bare["completeness"]["missing"]} >= {
        "name.ml", "profile_link", "office_or_election", "portrait",
    }  # fmt: skip
    incomplete = data(client.get("/staff/v1/people", {"complete": "false", "page_size": 200}))
    assert bare in [row["id"] for row in incomplete["rows"]]
    ordered = data(client.get("/staff/v1/people", {"sort": "completeness", "page_size": 200}))
    fills = [row["completeness"]["filled"] for row in ordered["rows"]]
    assert fills == sorted(fills)
    assert client.get("/staff/v1/people", {"missing": "photo"}).status_code == 400


@override_settings(**ON)
def test_one_person_has_every_detail(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    found = data(client.get(f"/staff/v1/people/{quote(pid, safe='')}"))
    assert found["record"]["id"] == pid
    kinds = {s["kind"] for s in found["sections"]}
    assert {"person_link", "office_term", "candidacy", "party_position"} <= kinds
    waiting = found["verification"]["waiting"]
    assert len(waiting) == found["verification"]["not_verified"]
    assert {w["field_label"] for w in waiting} >= {"Name (English)"}
    assert all(w["record_label"] and w["claim_id"] for w in waiting)
    assert found["completeness"]["counted"] == 7
    assert isinstance(found["affidavits"], list)
    assert found["merges"] == {"merged_into": None, "merged_from": []}
    term = next(s for s in found["sections"] if s["kind"] == "office_term")["rows"][0]
    assert "pap-post:" not in term["values"]["post_id"]["label"]
    party = data(client.get("/staff/v1/kinds/party/records"))["rows"][0]["id"]
    assert client.get(f"/staff/v1/people/{quote(party, safe='')}").status_code == 404

