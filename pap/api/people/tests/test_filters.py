"""People, representatives, elections and contests with the shared filters.

Needs the test database (same setup as pap/api/tests/test_api.py). The synthetic workbooks
load one MLA of AC 77 on the 2026 assembly term (2026 to 2031), the 2026 contest of AC 77,
and council members (a chairperson and a ward member) on the 2025-2030 council term.
"""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from pap.api.tests.test_api import AC77, get, loaded  # noqa: F401 (loaded is a fixture)

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def _terms(body: dict[str, Any]) -> set[str | None]:
    return {row["term"] for row in body["data"]}


def test_people_without_filters_lists_current_holders_only(loaded: None, client: Client) -> None:  # noqa: F811
    rows = get(client, "people")["data"]
    assert rows and all(r["is_current"] for r in rows)


def test_year_matches_terms_active_that_year(loaded: None, client: Client) -> None:  # noqa: F811
    assert _terms(get(client, "people", year=2027)) == {"2026", "2025-2030"}
    # in 2025 only the council term had started (the assembly term starts in 2026)
    assert _terms(get(client, "people", year=2025)) == {"2025-2030"}
    # nothing loaded was in office in 2022
    assert get(client, "people", year=2022)["data"] == []


def test_tenure_matches_overlapping_terms(loaded: None, client: Client) -> None:  # noqa: F811
    assert _terms(get(client, "people", tenure="2025-2030")) == {"2026", "2025-2030"}
    assert _terms(get(client, "people", tenure="2031-2035")) == {"2026"}
    assert get(client, "people", tenure="2015-2020")["data"] == []


def test_election_type_splits_levels(loaded: None, client: Client) -> None:  # noqa: F811
    mlas = get(client, "people", election_type="assembly")["data"]
    council = get(client, "people", election_type="local_body", year=2027)["data"]
    assert mlas and {r["level"] for r in mlas} == {"mla"}
    assert council and {r["level"] for r in council} <= {"local_body_head", "ward_member"}
    assert get(client, "people", election_type="lok_sabha")["data"] == []


def test_place_narrows_the_list(loaded: None, client: Client) -> None:  # noqa: F811
    rows = get(client, "people", place=AC77, year=2027, election_type="assembly")["data"]
    assert rows and {r["place"]["id"] for r in rows} == {AC77}


def test_representatives_take_the_same_filters(loaded: None, client: Client) -> None:  # noqa: F811
    path = f"places/{AC77}/representatives"
    now = get(client, path, level="mla")["data"]
    then = get(client, path, level="mla", year=2027)["data"]
    assert now and {r["term"] for r in then} == {"2026"}
    assert get(client, path, level="mla", year=2022)["data"] == []
    assert get(client, path, level="mla", election_type="lok_sabha")["data"] == []


def test_contests_and_elections_filter_by_type_and_years(loaded: None, client: Client) -> None:  # noqa: F811
    contests = get(client, "contests", election_type="assembly", tenure="2025-2027")["data"]
    assert contests and {c["election"]["year"] for c in contests} == {2026}
    assert get(client, "contests", election_type="lok_sabha")["data"] == []
    assert get(client, "contests", tenure="2015-2020")["data"] == []
    elections = get(client, "elections", election_type="assembly")["data"]
    # the stored type keeps the ECI kind: ac_general for the assembly
    assert elections and all(e["type"].startswith("ac_") for e in elections)
    assert get(client, "elections", election_type="lok_sabha", year=2026)["data"] == []


@pytest.mark.parametrize(
    "path,params",
    [
        ("people", {"year": "22"}),
        ("people", {"tenure": "2030-2025"}),
        ("people", {"year": "2022", "tenure": "2020-2025"}),
        ("people", {"election_type": "panchayat"}),
        ("contests", {"year": "abcd"}),
        ("elections", {"election_type": "panchayat"}),
    ],
)
def test_bad_filters_answer_400(
    loaded: None,  # noqa: F811
    client: Client,
    path: str,
    params: dict[str, str],
) -> None:
    assert client.get(f"/api/v1/{path}", params).status_code == 400
