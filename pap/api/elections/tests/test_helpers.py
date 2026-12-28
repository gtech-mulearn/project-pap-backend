"""The result calculations, without a database (planted cases)."""

from __future__ import annotations

from decimal import Decimal

from pap.api.elections.helpers import (
    as_int,
    contest_figures,
    declared_results,
    margin_votes,
    percent,
    positions,
    vote_order,
)


def test_percent_rounds_half_up_and_guards_zero() -> None:
    assert percent(1, 8) == Decimal("12.50")
    assert percent(1, 3) == Decimal("33.33")
    assert percent(5, 800) == Decimal("0.63")  # 0.625 rounds up
    assert percent(5, 0) is None
    assert percent(None, 10) is None
    assert percent(-5, 800) == Decimal("-0.63")


def test_as_int() -> None:
    assert as_int(5) == 5
    assert as_int("12") == 12
    assert as_int(None) is None
    assert as_int(True) is None
    assert as_int("35 lakh") is None


def test_positions_share_rank_on_a_tie() -> None:
    assert positions([300, 300, 100]) == [1, 1, 3]
    assert positions([]) == []
    assert positions([300, 100, None, None]) == [1, 2, None, None]


def test_vote_order_most_first_missing_last() -> None:
    assert vote_order([10, 30, 20]) == [1, 2, 0]
    assert vote_order([10, None, 20]) == [2, 0, 1]


def test_margin_is_over_the_best_other_candidate() -> None:
    assert margin_votes([500, 300, 100], 0) == 200
    assert margin_votes([500, 500, 100], 1) == 0


def test_no_margin_when_a_count_is_missing_or_contradicts_the_winner() -> None:
    assert margin_votes([500, 300, None], 0) is None
    assert margin_votes([500, None], 1) is None
    assert margin_votes([500, 300], 1) is None
    fig = contest_figures([None, 900, 400], [False, True, False], None, 2000, 1500)
    assert fig.order == [1, 2, 0]
    assert fig.positions == [1, 2, None]
    assert fig.margin_votes is None and fig.margin_pct_points is None


def test_tie_in_votes_keeps_declared_winner() -> None:
    fig = contest_figures([100, 100, 40], [False, True, False], nota=10, electors=500, polled=250)
    assert fig.positions == [1, 1, 3]
    assert fig.margin_votes == 0
    assert fig.valid_votes_calculated == 240
    assert fig.shares[0] == Decimal("40.00")  # 100 / (240 + 10)


def test_nota_counts_in_the_share_and_margin_percent() -> None:
    fig = contest_figures([600, 400], [True, False], nota=100, electors=1500, polled=1115)
    assert fig.shares == [Decimal("54.55"), Decimal("36.36")]
    assert fig.margin_votes == 200
    assert fig.margin_pct_points == Decimal("18.18")  # 200 / 1100
    assert fig.turnout_pct == Decimal("74.33")


def test_zero_electors_gives_no_turnout() -> None:
    assert contest_figures([5], [True], None, 0, 5).turnout_pct is None
    assert contest_figures([5], [True], None, None, 5).turnout_pct is None


def test_no_winner_declared_gives_no_margin() -> None:
    fig = contest_figures([500, 300], [False, False], nota=0, electors=1000, polled=800)
    assert fig.margin_votes is None
    assert fig.margin_pct_points is None


def test_no_recorded_result_is_unknown_not_lost() -> None:
    assert declared_results([None, None, None]) == [None, None, None]
    assert declared_results([]) == []


def test_a_recorded_winner_means_the_others_did_not_win() -> None:
    assert declared_results([None, "won", "lost"]) == [False, True, False]


def test_a_recorded_loss_alone_says_nothing_about_the_others() -> None:
    assert declared_results(["lost", None]) == [False, None]


def test_one_candidate_has_no_margin() -> None:
    fig = contest_figures([500], [True], nota=0, electors=1000, polled=500)
    assert fig.margin_votes is None
    assert fig.shares == [Decimal("100.00")]
    assert fig.positions == [1]


def test_no_votes_at_all() -> None:
    fig = contest_figures([None, None], [False, False], nota=None, electors=None, polled=None)
    assert fig.valid_votes_calculated is None
    assert fig.shares == [None, None]


def test_margin_uses_second_in_vote_order_not_second_row() -> None:
    assert margin_votes([700, 200, 100], 0) == 500
    assert margin_votes([700, 200, 100], None) is None
    assert margin_votes([700], 0) is None
