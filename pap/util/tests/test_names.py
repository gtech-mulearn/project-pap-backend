"""Search keys for names: every way of typing a name folds to the same key."""

from __future__ import annotations

import pytest

from pap.util.names import query_keys, search_key

SATHEESAN = [
    "V. D. Satheesan",
    "Shri V. D. Satheesan",
    "v d satheesan",
    "vd satheesan",
    "v.d.satheesan",
    "V D Sadishan",
    "vd sadishan",
]


@pytest.mark.parametrize("typed", SATHEESAN)
def test_every_typing_style_gives_the_same_key(typed: str) -> None:
    assert search_key(typed) == "vt satisan vtsatisan"


def test_joined_query_is_found_inside_the_stored_key() -> None:
    assert query_keys("vdsatheesan") == ["vtsatisan"]
    assert "vtsatisan" in (search_key("V. D. Satheesan") or "")


def test_a_single_word_and_empty_text() -> None:
    assert search_key("Satheesan") == "satisan"
    assert search_key("") is None and search_key(None) is None
    assert query_keys("...") == []


def test_names_that_differ_stay_different() -> None:
    assert search_key("Roji M John") != search_key("Anoop Jacob")
