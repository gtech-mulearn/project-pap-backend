"""Matching names and codes to PAP IDs (issue #88)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from pap.api.tests import pages
from pap.api.works.tests.seed import Seed
from pap.db.models import PlaceCurrent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def ask(client: Client, text: str, **more: Any) -> list[Any]:
    raw = json.dumps({"q0": {"query": text, **more}})
    answer = client.post("/api/v1/reconcile", {"queries": raw})
    assert answer.status_code == 200, answer.content
    assert client.get("/api/v1/reconcile", {"queries": raw}).json() == answer.json()
    result: list[Any] = answer.json()["q0"]["result"]
    return result


def test_openrefine_can_read_what_the_service_offers(client: Client) -> None:
    manifest = client.get("/api/v1/reconcile").json()
    assert "0.2" in manifest["versions"] and manifest["name"]
    assert {t["id"] for t in manifest["defaultTypes"]} == {"place", "person"}


def test_codes_and_ids_are_certain(client: Client) -> None:
    seed = Seed()
    seat, body = seed.places["ac"].public_id, seed.places["body"].public_id
    PlaceCurrent.objects.filter(public_id=body).update(lgd_code="252224")
    for text, expected in (("ac:77", seat), ("AC 77", seat), ("252224", body), (body, body)):
        found = ask(client, text)
        assert [(r["id"], r["match"]) for r in found] == [(expected, True)], text
    assert ask(client, "ac:99") == ask(client, "999999") == ask(client, "pap-person:none") == []
    assert ask(client, "ac:77", type="local_body") == []

    listed = pages.get(client, "places", lgd_code="252224")["data"]
    assert [p["id"] for p in listed] == [body]
    seats = pages.get(client, "places", eci_number="77", type="assembly_constituency")["data"]
    assert [p["id"] for p in seats] == [seat]


def test_one_exact_name_is_certain_and_two_are_not(client: Client) -> None:
    seed = Seed()
    (only,) = [r for r in ask(client, "Test Grama Panchayat") if r["match"]]
    assert only["id"] == seed.places["body"].public_id
    near = ask(client, "Test Grama Panchayath")
    assert near and not any(r["match"] for r in near)
    PlaceCurrent.objects.filter(public_id=seed.places["ac"].public_id).update(
        name={"en": "Test Grama Panchayat"}
    )
    both = ask(client, "Test Grama Panchayat")
    assert len([r for r in both if r["score"] == 100]) == 2
    assert not any(r["match"] for r in both)


def test_a_person_found_by_name_is_never_certain(client: Client, tmp_path: Path) -> None:
    pages.load(tmp_path, pages.rows())
    found = ask(client, "Test Councillor Three", type="person")
    assert found[0]["name"] == "Test Councillor Three" and not any(r["match"] for r in found)
    (same,) = ask(client, found[0]["id"])
    assert same["match"] and same["id"] == found[0]["id"]


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "no json",
        "[]",
        '{"q0": "x"}',
        '{"q0": {}}',
        '{"q0": {"query": "x", "type": "planet"}}',
        '{"q0": {"query": "x", "type": 5}}',
        '{"q0": {"query": "x", "limit": 0}}',
        '{"q0": {"query": "a\\u0000b"}}',
        json.dumps({"q0": {"query": "x" * 201}}),
        json.dumps({f"q{n}": {"query": "x"} for n in range(21)}),
    ],
)
def test_a_wrong_question_is_refused(client: Client, raw: str) -> None:
    assert client.post("/api/v1/reconcile", {"queries": raw}).status_code == 400
