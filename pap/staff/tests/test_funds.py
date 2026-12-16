"""Fund schemes, fund statements and local-body loans through the staff edit API. The
figures are the official numbers as published (raw values, rule 5): a corrected figure
supersedes the old one, and the totals worked out from them follow. A withdrawn statement or
loan leaves the place's funds page and its debt total."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SDF = "pap-scheme:kl/test_sdf"
STATEMENT = {
    "url": "https://example.org/finance/sdf-2026-27.pdf",
    "title": "SDF statement 2026-27",
    "publisher": "Test Finance Department",
    "record_type": "financial_statement",
    "document_on": "2027-03-31",
}
LOAN_PAPER = {
    "url": "https://example.org/lsgd/loans/testtown.pdf",
    "title": "Loan register, Testtown Municipality",
    "publisher": "Test Local Self Government Department",
    "record_type": "financial_statement",
}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def add(client: Client, kind: str, values: dict[str, Any], source: Any, **extra: Any) -> Any:
    body = {"values": values, "reason": REASON, "source": source, **extra}
    return send(client, "post", f"/staff/v1/kinds/{kind}/records", body)


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def rows(table: str) -> list[dict[str, Any]]:
    """The projection rows by column, without the bookkeeping columns."""
    if table not in ("fund_scheme_current", "fund_position_current", "loan_current"):
        raise ValueError(table)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT * FROM {table} ORDER BY public_id")  # noqa: S608
        names = [c.name for c in cursor.description]
        out = []
        for row in cursor.fetchall():
            found = dict(zip(names, row, strict=True))
            for key in ("id", "created_at", "created_by", "updated_at", "updated_by"):
                found.pop(key)
            if isinstance(found["fact_refs"], str):
                found["fact_refs"] = json.loads(found["fact_refs"])
            out.append(found)
        return out


def statement() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT public_id FROM fund_position_current ORDER BY public_id LIMIT 1")
        return str(cursor.fetchone()[0])


def funds(client: Client, place: str = pages.AC77) -> Any:
    return pages.get(client, "funds", place=place)["data"]


def test_rebuilding_funds_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.load(tmp_path)
    for table in ("fund_scheme_current", "fund_position_current"):
        loaded = rows(table)
        assert loaded, table
        with connection.cursor() as cursor:
            ledger = Ledger(cursor, connection.connection)
            ledger.act_as("importer")
            for item in loaded:
                Projector(ledger).rebuild(item["entity_id"])
        rebuilt = rows(table)
        assert len(rebuilt) == len(loaded), table
        for before, after in zip(loaded, rebuilt, strict=True):
            old, new = before.pop("fact_refs"), after.pop("fact_refs")
            assert before == after, table
            assert {k: new.get(k) for k in old} == old, table


# ---------------------------------------------------------------- fund schemes


@override_settings(**ON)
def test_correct_a_fund_scheme(client: Client, loaded: None) -> None:
    response = edit(
        client,
        SDF,
        {"short_name.en": "SDF", "fund_group_code": "MLA fund", "government_level_code": "state"},
    )
    assert response.status_code == 200, response.content
    [position] = funds(client)["positions"]
    assert position["fund"]["group"] == "mla_fund"
    assert edit(client, SDF, {"fund_group_code": "slush_fund"}).status_code == 400
    assert edit(client, SDF, {"scheme_code": "sdf2"}).status_code == 422
    assert edit(client, SDF, {"name.en": None}).status_code == 400
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_fund_in_use_stays(client: Client, loaded: None) -> None:
    held = withdraw(client, SDF)
    assert held.status_code == 409 and held.json()["error"]["code"] == "still_used"
    used = {u["kind"] for u in held.json()["error"]["details"]["used_by"]}
    assert {"fund_position", "work"} <= used


@override_settings(**ON)
def test_add_a_fund_scheme(client: Client, loaded: None) -> None:
    values = {"scheme_code": "Test ADS", "name.en": "Test Asset Development Scheme"}
    added = add(client, "fund_scheme", values, STATEMENT)
    assert added.status_code == 201, added.content
    assert added.json()["data"]["id"] == "pap-scheme:kl/test_ads"
    assert add(client, "fund_scheme", values, STATEMENT).status_code == 409
    renamed = {**values, "scheme_code": "tads", "name.en": "test asset  development scheme"}
    twin = add(client, "fund_scheme", renamed, STATEMENT)
    assert twin.status_code == 409 and twin.json()["error"]["code"] == "possible_duplicate"
    union = add(
        client,
        "fund_scheme",
        {"scheme_code": "pmgsy", "name.en": "Test Rural Roads", "government_level_code": "union"},
        STATEMENT,
    )
    assert union.status_code == 201 and union.json()["data"]["id"] == "pap-scheme:in/pmgsy"
    national = add(
        client,
        "fund_scheme",
        {
            "scheme_code": "nhm",
            "name.en": "Test Health Mission",
            "government_level_code": "national",
        },
        STATEMENT,
    )
    assert national.status_code == 201 and national.json()["data"]["id"] == "pap-scheme:in/nhm"
    gone = withdraw(client, "pap-scheme:kl/test_ads")
    assert gone.status_code == 200, gone.content
    assert "pap-scheme:kl/test_ads" not in [r["public_id"] for r in rows("fund_scheme_current")]


# ---------------------------------------------------------------- fund statements


@override_settings(**ON)
def test_correct_a_statement_figure(client: Client, loaded: None) -> None:
    position = statement()
    response = edit(client, position, {"released_paise": 20_000_000, "spent_paise": 1_500_000})
    assert response.status_code == 200, response.content
    [shown] = funds(client)["positions"]
    assert shown["released_paise"]["value"] == 20_000_000
    assert shown["spent_paise"]["value"] == 1_500_000
    for value in ("2 crore", -1, 10.5):
        assert edit(client, position, {"allocated_paise": value}).status_code == 400, value
    for field, value in (("financial_year_start", 2024), ("statement_as_of", "2026-04-30")):
        assert edit(client, position, {field: value}).status_code == 422, field
    assert edit(client, position, {"currency_code": "USD"}).status_code == 400
    assert edit(client, position, {"currency_code": None}).status_code == 400


@override_settings(**ON)
def test_add_and_withdraw_a_statement(client: Client, loaded: None) -> None:
    values = {
        "scheme_id": SDF,
        "recipient_id": pages.AC77,
        "financial_year_start": 2026,
        "statement_as_of": "2027-03-31",
        "currency_code": "INR",
        "allocated_paise": 50_000_000,
        "released_paise": 10_000_000,
    }
    unsourced = send(
        client,
        "post",
        "/staff/v1/kinds/fund_position/records",
        {"values": values, "reason": REASON},
    )
    assert unsourced.status_code == 400
    added = add(client, "fund_position", values, STATEMENT)
    assert added.status_code == 201, added.content
    position = added.json()["data"]["id"]
    assert added.json()["data"]["valid_from"] == "2027-03-31"
    assert position.startswith(ids.fund_position(SDF, pages.AC77, 2026, "2027-03-31", "staff/"))
    assert add(client, "fund_position", values, STATEMENT).status_code == 409
    years = [p["financial_year_start"] for p in funds(client)["positions"]]
    assert years == [2026, 2025]
    assert withdraw(client, position).status_code == 200
    assert [p["financial_year_start"] for p in funds(client)["positions"]] == [2025]
    assert restore(client, position).status_code == 200
    assert len(funds(client)["positions"]) == 2
    party = add(client, "fund_position", {**values, "recipient_id": "pap-party:in/tpa"}, STATEMENT)
    assert party.status_code == 400
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- loans


@override_settings(**ON)
def test_a_loan_from_add_to_withdrawal(client: Client, loaded: None) -> None:
    values = {
        "borrower_local_body_id": pages.BODY,
        "lender_name.en": "Test Urban Bank",
        "agreement_reference": "LN-7/2028",
        "purpose.en": "Market complex",
        "currency_code": "INR",
        "borrowed_paise": 100_000_000,
        "outstanding_paise": 60_000_000,
        "balance_as_of": "2031-03-31",
        "interest_rate_pct": 8.5,
        "start_on": "2028-04-01",
        "last_repayment_year": 2038,
    }
    seat = add(client, "loan", {**values, "borrower_local_body_id": pages.AC77}, LOAN_PAPER)
    assert seat.status_code == 400  # only a local body borrows
    added = add(client, "loan", values, LOAN_PAPER)
    assert added.status_code == 201, added.content
    loan = added.json()["data"]["id"]
    assert loan == ids.loan(pages.BODY, "ln-7-2028")
    assert added.json()["data"]["valid_from"] == "2031-03-31"
    debt = pages.get(client, "loans", place=pages.BODY)["data"]
    assert [x["lender"] for x in debt["loans"]] == [{"en": "Test Urban Bank"}]
    assert debt["debt"] is not None

    paid = edit(client, loan, {"outstanding_paise": 50_000_000})
    assert paid.status_code == 200, paid.content
    shown = pages.get(client, "loans", place=pages.BODY)["data"]["loans"][0]
    assert shown["outstanding_paise"]["value"] == 50_000_000
    for values_bad in (
        {"interest_rate_pct": 140},
        {"end_on": "2027-01-01"},
        {"balance_as_of": "2027-01-01"},
    ):
        refused = edit(client, loan, values_bad)
        assert refused.status_code == 422, values_bad
    for values_bad in (
        {"outstanding_paise": "5 crore"},
        {"last_repayment_year": 38},
        {"purpose.ml": "Market complex"},
    ):
        assert edit(client, loan, values_bad).status_code == 400, values_bad
    assert add(client, "loan", values, LOAN_PAPER).status_code == 409

    assert withdraw(client, loan).status_code == 200
    assert pages.get(client, "loans", place=pages.BODY)["data"] == {"debt": None, "loans": []}
    assert restore(client, loan).status_code == 200
    assert len(pages.get(client, "loans", place=pages.BODY)["data"]["loans"]) == 1
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_find_each_kind(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [x["id"] for x in response.json()["data"]["records"]]

    assert found("fund_scheme", "special development") == [SDF]
    assert found("fund_position", "testac") == [statement()]
    assert found("loan", "bank") == []
