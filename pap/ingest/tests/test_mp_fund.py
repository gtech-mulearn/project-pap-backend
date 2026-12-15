"""The 'mp fund' sheet: MPLADS figures per MP, checked, then loaded as fund positions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client

from pap.ingest import text
from pap.ingest.tests import factories
from pap.ingest.workbooks import read_workbook

PC12 = "ocd-division/country:in/state:kl/delimitation:2008/pc:12"
SCHEME = "pap-scheme:in/mplads"
POSITION = f"pap-fundposition:in/mplads#{PC12}@2026/2026-12-04/esakshi/ls18"


# ---------------------------------------------------------------- reading


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (162177260.11, (16217726011, None)),
        (147000000.0, (14700000000, None)),
        (500, (50000, None)),
        ("1,64,674.5", (16467450, None)),
        (None, (None, None)),
        # A formula's binary noise and an exponent are still exact amounts.
        (1234.5600000000001, (123456, None)),
        (1e16, (10**18, None)),
    ],
)
def test_paise_is_exact(value: object, expected: tuple[int | None, None]) -> None:
    assert text.paise(value) == expected


@pytest.mark.parametrize("value", ["16.22 crore", "35 lakh", -5, 1.005, True])
def test_paise_rejects_words_signs_and_fractions_of_paise(value: object) -> None:
    assert text.paise(value)[1] is not None


def test_clean_mp_fund_sheet_passes(tmp_path: Path) -> None:
    path = factories.write(tmp_path / "o.xlsx", factories.officials_with_mp_fund())
    batch = read_workbook(path)
    assert batch.errors == []
    [row] = batch.mp_fund
    assert (row.seat_number, row.tenure_key, row.election_key) == (12, "ls18", "lok-sabha-2024")
    # Only what the dashboard states: no calamity amount ("None listed"), no works figures.
    assert row.values == {"allocated_paise": 16217726011}
    assert row.cite.locator["serial_number"] == 448
    assert row.cite.locator["report"] == "Allocated Limit for Hon'ble MPs"
    assert batch.sources["esakshi-mplads"].url.startswith("https://mplads.mospi.gov.in/")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"Allocated limit (₹)": "16.22 crore"}, "rupee amount"),
        ({"Works sanctioned (no.)": 2.5}, "whole number"),
        ({"MP name": "Someone Else"}, "not the sitting MP"),
        ({"Tenure end": "2023-01-01"}, "before Tenure start"),
        ({"Tenure": "19th Lok Sabha"}, "Tenure must name"),
        ({"Source": None}, "eSAKSHI report"),
        ({"Data as on": None}, "Data as on"),
        ({"Lok Sabha constituency": "PC 99 \N{EN DASH} Nowhere"}, "not in the pilot"),
        ({"Name in Malayalam": "Test എംപി"}, "Latin letters"),
        ({"Allocated limit (₹)": None, "Amount consented for calamity (₹)": None}, "no figures"),
    ],
)
def test_planted_errors_reject_mp_fund(
    tmp_path: Path, overrides: dict[str, Any], message: str
) -> None:
    sheets = factories.officials_with_mp_fund(factories.mp_fund_row(**overrides))
    batch = read_workbook(factories.write(tmp_path / "o.xlsx", sheets))
    assert any(message in e for e in batch.errors), batch.errors


def test_none_listed_in_a_count_column_is_no_value(tmp_path: Path) -> None:
    row = factories.mp_fund_row(**{"Works completed (no.)": "None listed"})
    batch = read_workbook(
        factories.write(tmp_path / "o.xlsx", factories.officials_with_mp_fund(row))
    )
    assert batch.errors == []
    assert "works_completed_count" not in batch.mp_fund[0].values


def test_same_seat_twice_is_rejected(tmp_path: Path) -> None:
    sheets = factories.officials_with_mp_fund(factories.mp_fund_row(), factories.mp_fund_row())
    batch = read_workbook(factories.write(tmp_path / "o.xlsx", sheets))
    assert any("also on row" in e for e in batch.errors), batch.errors


# ---------------------------------------------------------------- loading


def _one(query: str, *params: Any) -> tuple[Any, ...]:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
    assert row is not None
    return tuple(row)


@pytest.fixture
def loaded(tmp_path: Path) -> Path:
    path = factories.write(tmp_path / "officials.xlsx", factories.officials_with_mp_fund())
    call_command("load_workbook", str(path))
    return path


@pytest.mark.db
@pytest.mark.django_db
def test_mp_fund_loads_as_a_cited_fund_position(loaded: Path) -> None:
    assert _one(
        "SELECT scheme_code, name->>'en', short_name->>'en', fund_group_code, state_code "
        "FROM fund_scheme_current WHERE public_id = %s",
        SCHEME,
    ) == (
        "mplads",
        "Members of Parliament Local Area Development Scheme",
        "MPLADS",
        "mp_fund",
        "in",
    )
    row = _one(
        "SELECT p.financial_year_start, p.statement_as_of::text, p.statement_key, "
        "p.currency_code, p.allocated_paise, p.sanctioned_paise, p.spent_paise, e.public_id "
        "FROM fund_position_current p JOIN entity e ON e.id = p.recipient_id "
        "WHERE p.public_id = %s",
        POSITION,
    )
    assert row == (2026, "2026-12-04", "esakshi/ls18", "INR", 16217726011, None, None, PC12)
    # The amount is a claim citing the dashboard row, dated from the 'Data as on' day.
    claim = _one(
        "SELECT c.value::text, c.valid_from::text, c.source_locator->>'serial_number' "
        "FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE e.public_id = %s AND c.field_key = 'allocated_paise'",
        POSITION,
    )
    assert claim == ("16217726011", "2026-12-04", "448")


@pytest.mark.db
@pytest.mark.django_db
def test_mp_fund_reload_adds_nothing(loaded: Path) -> None:
    before = _one("SELECT (SELECT count(*) FROM claim), (SELECT count(*) FROM entity)")
    call_command("load_workbook", str(loaded))
    assert _one("SELECT (SELECT count(*) FROM claim), (SELECT count(*) FROM entity)") == before


@pytest.mark.db
@pytest.mark.django_db
def test_funds_api_shows_the_mp_fund_on_the_lok_sabha_seat(loaded: Path, client: Client) -> None:
    response = client.get("/api/v1/funds", {"place": PC12})
    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["coverage"] == {"funds": "available"}
    [position] = data["positions"]
    assert position["fund"]["name"]["en"] == "Members of Parliament Local Area Development Scheme"
    assert position["fund"]["group"] == "mp_fund"
    assert position["allocated_paise"]["value"] == 16217726011
    assert position["allocated_paise"]["verified"] is False  # shows "?" until a checker verifies
    assert position["spent_paise"] is None  # not stated: not zero


def test_only_mp_fund_ignores_the_other_sheets(tmp_path: Path) -> None:
    sheets = factories.officials_with_mp_fund()
    sheets["elections"][3][13] = "35 lakh"  # a problem elsewhere does not block the fund rows
    path = factories.write(tmp_path / "o.xlsx", sheets)
    assert read_workbook(path).errors
    batch = read_workbook(path, only_mp_fund=True)
    assert batch.errors == []
    assert [r.seat_number for r in batch.mp_fund] == [12]
    assert (batch.candidates, batch.sitting) == ([], [])
    assert list(batch.sources) == ["esakshi-mplads"]


def test_only_mp_fund_still_checks_the_fund_rows(tmp_path: Path) -> None:
    sheets = factories.officials_with_mp_fund(factories.mp_fund_row(**{"MP name": "Someone"}))
    batch = read_workbook(factories.write(tmp_path / "o.xlsx", sheets), only_mp_fund=True)
    assert any("not the sitting MP" in e for e in batch.errors), batch.errors
