"""People, representatives, parties, elections and contests with the shared filters.

Needs the test database (same setup as pap/api/tests/test_api.py): the synthetic workbooks
load assembly 2026 and 2021 and Lok Sabha 2024 and 2019.
"""

from __future__ import annotations

import pytest
from django.test import Client

from pap.api.tests.test_api import AC77, get, loaded  # noqa: F401 (loaded is a fixture)

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def _terms(body: dict) -> set[str | None]:  # type: ignore[type-arg]
    return {row["term"] for row in body["data"]}


def test_people_without_filters_lists_current_holders_only(loaded: None, client: Client) -> None:  # noqa: F811
    rows = get(client, "people")["data"]
    assert rows and all(r["is_current"] for r in rows)


def test_year_lists_past_terms_too(loaded: None, client: Client) -> None:  # noqa: F811
    body = get(client, "people", year=2022)
    terms = _terms(body)
    assert terms and terms <= {"2019", "2021"}  # 2024 and 2026 had not started
    assert not all(r["is_current"] for r in body["data"])


def test_election_type_splits_mp_and_mla(loaded: None, client: Client) -> None:  # noqa: F811
    mps = get(client, "people", election_type="lok_sabha", year=2025)["data"]
    mlas = get(client, "people", election_type="assembly", year=2025)["data"]
    assert mps and {r["level"] for r in mps} == {"mp"}
    assert mlas and {r["level"] for r in mlas} == {"mla"}


def test_place_narrows_the_list(loaded: None, client: Client) -> None:  # noqa: F811
    rows = get(client, "people", place=AC77, year=2022, election_type="assembly")["data"]
    assert rows and {r["place"]["id"] for r in rows} == {AC77}


def test_representatives_take_the_same_filters(loaded: None, client: Client) -> None:  # noqa: F811
    now = get(client, f"places/{AC77}/representatives", level="mla")["data"]
    then = get(client, f"places/{AC77}/representatives", level="mla", year=2022)["data"]
    assert now and then
    assert {r["term"] for r in then} <= {"2019", "2021"}


def test_contests_and_elections_filter_by_type_and_years(loaded: None, client: Client) -> None:  # noqa: F811
    contests = get(client, "contests", election_type="assembly", tenure="2020-2022")["data"]
    assert contests and {c["election"]["year"] for c in contests} == {2021}
    elections = get(client, "elections", election_type="lok_sabha")["data"]
    assert elections and all(e["type"] == "lok_sabha" for e in elections)


@pytest.mark.parametrize(
    "path,params",
    [
        ("people", {"year": "22"}),
        ("people", {"tenure": "2030-2025"}),
        ("people", {"year": "2022", "tenure": "2020-2025"}),
        ("people", {"election_type": "panchayat"}),
        ("contests", {"year": "abcd"}),
    ],
)
def test_bad_filters_answer_400(
    loaded: None,  # noqa: F811
    client: Client,
    path: str,
    params: dict[str, str],
) -> None:
    assert client.get(f"/api/v1/{path}", params).status_code == 400
