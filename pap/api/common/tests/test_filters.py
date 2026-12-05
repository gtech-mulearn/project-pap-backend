"""The shared people filters: parsing and the term-period rules (no database needed)."""

from __future__ import annotations

import pytest
from django.http import QueryDict
from rest_framework.exceptions import APIException

from pap.api.common.constants import MAX_PLACES
from pap.api.common.filters import (
    PeopleFilters,
    keys_overlapping,
    parse_filters,
    term_period,
)

KEYS = ["2019", "2021", "2024", "2026", "2025-2030", "2020-2025"]


def test_no_params_is_the_old_behaviour() -> None:
    f = parse_filters({})
    assert f == PeopleFilters()
    assert not f.wants_history


def test_year_and_tenure_parse() -> None:
    assert parse_filters({"year": "2022"}).period == (2022, 2022)
    assert parse_filters({"tenure": "2025-2030"}).period == (2025, 2030)
    assert parse_filters({"year": "2022"}).wants_history


def test_place_and_election_type_pass_through() -> None:
    f = parse_filters({"place": "ocd-division/x", "election_type": "assembly"})
    assert f.places == ("ocd-division/x",) and f.election_type == "assembly"
    assert not f.wants_history  # no period: still current holders


def test_several_places_as_a_comma_list() -> None:
    f = parse_filters({"place": "ocd-division/a, ocd-division/b,,ocd-division/a"})
    assert f.places == ("ocd-division/a", "ocd-division/b")  # trimmed, no blanks, no repeats


def test_several_places_as_a_repeated_param() -> None:
    params = QueryDict("place=ocd-division/a&place=ocd-division/b,ocd-division/c")
    assert parse_filters(params).places == ("ocd-division/a", "ocd-division/b", "ocd-division/c")


def test_too_many_places_is_a_400() -> None:
    many = ",".join(f"ocd-division/p{i}" for i in range(MAX_PLACES + 1))
    with pytest.raises(APIException) as err:
        parse_filters({"place": many})
    assert err.value.status_code == 400


@pytest.mark.parametrize(
    "params",
    [
        {"year": "22"},
        {"year": "abcd"},
        {"tenure": "2030-2025"},
        {"tenure": "2025"},
        {"tenure": "2025-30"},
        {"year": "2022", "tenure": "2020-2025"},
        {"election_type": "panchayat"},
    ],
)
def test_bad_values_are_rejected(params: dict[str, str]) -> None:
    with pytest.raises(APIException) as err:
        parse_filters(params)
    assert err.value.status_code == 400


def test_term_period_from_key() -> None:
    assert term_period("2025-2030") == (2025, 2030)
    assert term_period("2021") == (2021, 2026)  # an election year runs five years
    assert term_period("unknown") is None


def test_year_matches_terms_active_that_year() -> None:
    # 2022: the 2019 Lok Sabha (2019-2024), the 2021 assembly (2021-2026) and the
    # 2020-2025 council; not the 2024 Lok Sabha or the 2025-2030 council
    got = set(keys_overlapping(KEYS, (2022, 2022)))
    assert got == {"2021", "2020-2025", "2019"}  # 2019 runs 2019-2024
    assert "2024" not in got and "2025-2030" not in got


def test_tenure_matches_overlapping_terms() -> None:
    got = set(keys_overlapping(KEYS, (2025, 2030)))
    assert {"2025-2030", "2021", "2024", "2026", "2020-2025"} <= got
    assert "2019" not in got  # 2019-2024 ends before 2025
