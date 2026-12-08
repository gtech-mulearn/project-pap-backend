"""Source record page: metadata, pages that use it, link-only sources hidden."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    return Seed()


def call(client: Client, path: str, **params: Any) -> Any:
    return client.get(f"/api/v1/{path}", params)


def test_record_page_shape(client: Client, seed: Seed) -> None:
    seed.work("w1", title="Road repair")
    response = call(client, f"records/{seed.source.hash12}")
    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    assert data["hash12"] == seed.source.hash12
    assert data["type"] == "government_order"
    assert data["title"] == {"en": "Test official-order"}
    assert data["issued_by"] == {"en": "Test department"}
    assert data["original_url"] == "https://example.test/order.pdf"
    assert data["is_archived"] is False
    assert data["download_url"] is None
    assert set(data) >= {"id", "licence", "sha256", "languages", "page_count", "collected_at"}
    assert [u["id"] for u in data["used_by"]] == ["pap-work:test/w1"]
    used = data["used_by"][0]
    assert (used["type"], used["kind"], used["field_count"]) == ("work", "work", 1)
    assert used["name"] == {"en": "Road repair"}
    assert body["meta"]["total"] == 1 and body["meta"]["limit"] == 50


def test_record_without_users_has_an_empty_list(client: Client, seed: Seed) -> None:
    data = call(client, f"records/{seed.source.hash12}").json()["data"]
    assert data["used_by"] == []


def test_used_by_is_paged_and_ordered_by_type_then_name(client: Client, seed: Seed) -> None:
    for slug in ("b", "a", "c"):
        seed.work(slug, title=f"Work {slug}")
    page = call(client, f"records/{seed.source.hash12}", limit=2, offset=1).json()
    assert [u["id"] for u in page["data"]["used_by"]] == ["pap-work:test/b", "pap-work:test/c"]
    assert page["meta"] == {"lang": "en", "total": 3, "limit": 2, "offset": 1}
    assert "offset=0" in page["links"]["prev"]


def test_link_only_record_is_never_shown(client: Client, seed: Seed) -> None:
    seed.claims(seed.work("w1"), {"x": 1}, source=seed.hidden_source)
    response = call(client, f"records/{seed.hidden_source.hash12}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_unknown_record_and_bad_paging(client: Client, seed: Seed) -> None:
    assert call(client, "records/abcdefabcdef").status_code == 404
    assert call(client, "records/zz").status_code == 404  # not a 12-character hash
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}, {"limit": "x"}):
        response = call(client, f"records/{seed.source.hash12}", **params)
        assert response.status_code == 400, params
    assert call(client, f"records/{seed.source.hash12}", lang="fr").status_code == 400


def test_etag_answers_304(client: Client, seed: Seed) -> None:
    first = call(client, f"records/{seed.source.hash12}")
    again = client.get(
        f"/api/v1/records/{seed.source.hash12}", headers={"If-None-Match": first["ETag"]}
    )
    assert again.status_code == 304
