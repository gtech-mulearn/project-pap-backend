"""Fund and loan endpoints and place_debt, against synthetic positions and loans."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from django.test import Client

from pap.api.funds.helpers import place_debt
from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    return Seed()


def get(client: Client, path: str, **params: Any) -> Any:
    response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == 200, response.content
    return response.json()


def test_funds_empty_state_says_not_added_yet(client: Client, seed: Seed) -> None:
    data = get(client, "funds", place=seed.places["ac"].public_id)["data"]
    assert data["positions"] == []
    assert data["loans"] == []
    assert data["coverage"] == {"funds": "not_added_yet"}
    assert data["place"] == {"id": seed.places["ac"].public_id, "name": {"en": "Seat AC 77"}}


def test_fund_positions_are_facts_newest_year_first(client: Client, seed: Seed) -> None:
    ads = seed.scheme("ads", "Area Development Scheme")
    sdf = seed.scheme("sdf", "Special Development Fund")
    seed.position(sdf, "ac", 2025, sanctioned=500)
    seed.position(ads, "ac", 2025, allocated=300, sanctioned=250)
    seed.position(ads, "ac", 2024, allocated=200)
    seed.position(ads, "pc", 2025, allocated=1)
    place = seed.places["ac"].public_id
    data = get(client, "funds", place=place)["data"]
    assert data["coverage"] == {"funds": "available"}
    assert [(p["financial_year_start"], p["fund"]["name"]["en"]) for p in data["positions"]] == [
        (2025, "Area Development Scheme"),
        (2025, "Special Development Fund"),
        (2024, "Area Development Scheme"),
    ]
    first = data["positions"][0]
    assert first["fund"]["group"] == "mla_fund"
    assert first["fund"]["id"] == ads.public_id
    assert first["allocated_paise"]["value"] == 300
    assert first["allocated_paise"]["verified"] is False
    assert first["allocated_paise"]["source"] == seed.source.hash12
    assert first["released_paise"] is None  # not stated: not zero
    assert first["as_of"] == seed.ago(30).isoformat()
    only = get(client, "funds", place=place, fy="2024-25")["data"]
    assert [p["financial_year_start"] for p in only["positions"]] == [2024]
    assert get(client, "funds", place=place, fy="2030")["data"]["positions"] == []


def test_a_later_statement_of_the_same_year_is_marked_latest(client: Client, seed: Seed) -> None:
    mplads = seed.scheme("mplads", "MPLADS")
    seed.position(mplads, "pc", 2026, allocated=147, days_ago=18)
    seed.position(mplads, "pc", 2026, allocated=149, days_ago=10, statement_key="s2")
    seed.position(mplads, "pc", 2025, allocated=100)
    data = get(client, "funds", place=seed.places["pc"].public_id)["data"]
    assert [
        (p["financial_year_start"], p["allocated_paise"]["value"], p["is_latest"])
        for p in data["positions"]
    ] == [(2026, 149, True), (2026, 147, False), (2025, 100, True)]


def test_funds_of_a_local_body_carry_its_loans(client: Client, seed: Seed) -> None:
    seed.loan("l1", "Zeta Bank", 100)
    data = get(client, "funds", place=seed.places["body"].public_id)["data"]
    assert [loan["lender"]["en"] for loan in data["loans"]] == ["Zeta Bank"]
    assert data["positions"] == []
    ac = get(client, "funds", place=seed.places["ac"].public_id)["data"]
    assert ac["loans"] == []


def test_loans_and_debt(client: Client, seed: Seed) -> None:
    body = seed.places["body"].public_id
    assert get(client, "loans", place=body)["data"] == {"debt": None, "loans": []}
    seed.loan("b", "Beta Bank", 300, borrowed=1000, balance_on=date(2026, 3, 31), rate=7.5)
    seed.loan("a", "Alpha Bank", 200, balance_on=date(2026, 5, 31))
    seed.loan("c", "Gamma Bank", None, balance_on=date(2026, 4, 30))
    data = get(client, "loans", place=body)["data"]
    assert data["debt"] == {
        "loan_count": 3,
        "outstanding_paise": 500,
        "balance_as_of": "2026-05-31",
    }
    assert [loan["lender"]["en"] for loan in data["loans"]] == [
        "Alpha Bank",
        "Beta Bank",
        "Gamma Bank",
    ]
    beta = data["loans"][1]
    assert beta["outstanding_paise"]["value"] == 300
    assert beta["borrowed_paise"]["value"] == 1000
    assert beta["interest_rate_pct"] == 7.5
    assert beta["as_of"] == "2026-03-31"
    assert beta["last_repayment_year"] == 2025
    assert data["loans"][2]["outstanding_paise"] is None
    assert place_debt(seed.places["body"].id) == {
        "loan_count": 3,
        "outstanding_paise": 500,
        "balance_as_of": date(2026, 5, 31),
    }
    assert place_debt(seed.places["ward1"].id) is None
    # The place page shows the same debt.
    summary = get(client, f"places/{body}")["data"]["summary"]
    assert summary["debt"]["outstanding_paise"] == 500
    other = get(client, f"places/{seed.places['ac'].public_id}")["data"]["summary"]
    assert other["debt"] is None


def test_a_place_that_is_not_a_body_has_no_loans(client: Client, seed: Seed) -> None:
    data = get(client, "loans", place=seed.places["ac"].public_id)["data"]
    assert data == {"debt": None, "loans": []}


def test_errors(client: Client, seed: Seed) -> None:
    assert client.get("/api/v1/funds").status_code == 400
    assert client.get("/api/v1/funds", {"place": ""}).status_code == 400
    assert client.get("/api/v1/funds", {"place": "ocd-division/nope"}).status_code == 404
    ac = seed.places["ac"].public_id
    assert client.get("/api/v1/funds", {"place": ac, "fy": "abcd"}).status_code == 400
    assert client.get("/api/v1/funds", {"place": ac, "on": "2026-01-01"}).status_code == 501
    assert client.get("/api/v1/funds", {"place": ac, "lang": "fr"}).status_code == 400
    assert client.get("/api/v1/loans").status_code == 400
    assert client.get("/api/v1/loans", {"place": "ocd-division/nope"}).status_code == 404
    # The old loans view never looked at ?on=.
    assert client.get("/api/v1/loans", {"place": ac, "on": "2026-01-01"}).status_code == 200
    assert client.post("/api/v1/loans").status_code == 405
