"""Search over the names of published records."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    seed = Seed()
    seed.work("w1", title="Kalamassery road repair")
    seed.work("w2", title="Harbour lighting")
    return seed


def call(client: Client, **params: Any) -> Any:
    return client.get("/api/v1/search", params)


def found(client: Client, **params: Any) -> list[dict[str, Any]]:
    response = call(client, **params)
    assert response.status_code == 200, response.content
    data: list[dict[str, Any]] = response.json()["data"]
    return data


def test_substring_match_and_shape(client: Client, seed: Seed) -> None:
    body = call(client, q="road").json()
    assert body["meta"]["limit"] == 50 and body["meta"]["total"] == 1
    item = body["data"][0]
    assert item["id"] == "pap-work:test/w1"
    assert item["type"] == "work"
    assert item["subtype"] == "road"
    assert item["name"] == {"en": "Kalamassery road repair"}
    assert item["slug"] is None
    assert item["url"] is None  # only a source has a link of its own
    assert 0 <= item["score"] <= 1


def test_a_source_result_carries_its_real_link(client: Client, seed: Seed) -> None:
    items = call(client, q="link-only", type="source").json()["data"]
    # The seed's hidden source never appears; the public one is found by its title.
    found = call(client, q="official-order", type="source").json()["data"]
    assert items == []
    assert [i["url"] for i in found] == ["https://example.test/order.pdf"]


def test_match_ignores_case_and_surrounding_spaces(client: Client, seed: Seed) -> None:
    assert [r["id"] for r in found(client, q="  HARBOUR ")] == ["pap-work:test/w2"]


def test_similar_spelling_matches(client: Client, seed: Seed) -> None:
    assert [r["id"] for r in found(client, q="Kalamasery road repare")] == ["pap-work:test/w1"]


def test_results_come_by_kind_and_the_type_filter_works(client: Client, seed: Seed) -> None:
    kinds = [r["type"] for r in found(client, q="Test")]
    assert "place" in kinds
    assert kinds == sorted(
        kinds, key=["place", "person", "promise", "work", "party", "election", "source"].index
    )
    assert {r["type"] for r in found(client, q="Test", type="place")} == {"place"}
    place = found(client, q="Grama", type="place")[0]
    assert place["slug"] == "test" and place["subtype"] == "local_body"


def test_limit_and_empty_result(client: Client, seed: Seed) -> None:
    assert len(found(client, q="Seat", limit=1)) == 1
    assert found(client, q="zzzzzzzz") == []


def test_bad_parameters(client: Client, seed: Seed) -> None:
    assert call(client).status_code == 400
    assert call(client, q="a").status_code == 400
    assert call(client, q=" a ").status_code == 400
    assert call(client, q="road", type="nonsense").status_code == 400
    assert call(client, q="road", limit=0).status_code == 400
    assert call(client, q="road", limit=101).status_code == 400
    assert call(client, q="road", lang="fr").status_code == 400
    assert call(client, q="road").status_code == 200
