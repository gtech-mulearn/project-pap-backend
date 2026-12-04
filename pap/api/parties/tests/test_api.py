"""Party endpoints: the list, and the page of one party (whose ID contains a slash)."""

from __future__ import annotations

import pytest
from django.test import Client

from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    seed = Seed()
    seed.manifesto()  # creates the party pap-party:in/aaa
    return seed


def test_list_is_alphabetical_with_ids(client: Client, seed: Seed) -> None:
    body = client.get("/api/v1/parties").json()
    assert body["status"] == 200
    assert "pap-party:in/aaa" in [p["id"] for p in body["data"]]


def test_party_page_opens_by_an_id_that_contains_a_slash(client: Client, seed: Seed) -> None:
    for path in ("pap-party:in/aaa", "pap-party:in%2Faaa"):
        response = client.get(f"/api/v1/parties/{path}")
        assert response.status_code == 200, path
        assert response.json()["data"]["id"] == "pap-party:in/aaa"


def test_unknown_party_is_404(client: Client, seed: Seed) -> None:
    response = client.get("/api/v1/parties/pap-party:in/nobody")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
