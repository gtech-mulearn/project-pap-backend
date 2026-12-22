"""Work status and money rules, without a database (planted cases)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from pap.api.works.helpers import (
    EventRow,
    as_date,
    months_before,
    pct_of,
    sum_known,
    work_money,
    work_status,
)

TODAY = date(2026, 12, 4)


def event(
    kind: str | None,
    on: date | None = None,
    amount: int | None = None,
    basis: str = "transaction",
) -> EventRow:
    return EventRow(uuid4(), "e", kind, None, on, None, amount, basis)


def test_no_event_is_no_record_never_not_started() -> None:
    assert work_status(None, [], TODAY) == "no_record"
    assert work_status(date(2027, 1, 1), [], TODAY) == "no_record"


@pytest.mark.parametrize(
    "kind", ["administrative_sanction", "technical_sanction", "release", "running_bill"]
)
def test_any_money_event_is_in_progress(kind: str) -> None:
    assert work_status(None, [event(kind, date(2026, 5, 1))], TODAY) == "in_progress"


def test_an_event_without_a_known_type_still_counts() -> None:
    assert work_status(None, [event(None)], TODAY) == "in_progress"


@pytest.mark.parametrize("kind", ["completion_certificate", "utilisation_certificate"])
def test_certificate_completes(kind: str) -> None:
    assert work_status(None, [event("release"), event(kind)], TODAY) == "completed"


def test_revised_order_is_modified() -> None:
    assert work_status(None, [event("administrative_sanction"), event("revised_order")], TODAY) == (
        "modified"
    )


def test_cancellation_is_dropped_and_beats_a_certificate() -> None:
    events = [event("completion_certificate"), event("cancellation")]
    assert work_status(None, events, TODAY) == "dropped"


def test_stop_order_is_stalled_even_with_recent_events() -> None:
    events = [event("release", date(2026, 11, 1)), event("stop_order")]
    assert work_status(None, events, TODAY) == "stalled"


def test_stalled_when_overdue_and_quiet_for_twelve_months() -> None:
    old = [event("release", date(2025, 11, 1))]
    assert work_status(date(2025, 6, 1), old, TODAY) == "stalled"


def test_overdue_with_a_recent_event_keeps_going() -> None:
    recent = [event("release", date(2026, 6, 1))]
    assert work_status(date(2025, 6, 1), recent, TODAY) == "in_progress"


def test_overdue_by_less_than_twelve_months_is_not_stalled() -> None:
    assert work_status(date(2026, 1, 1), [event("release", date(2025, 1, 1))], TODAY) == (
        "in_progress"
    )


def test_overdue_with_no_events_at_all_has_no_record() -> None:
    assert work_status(date(2024, 1, 1), [], TODAY) == "no_record"


def test_an_undated_event_never_makes_a_work_look_quiet() -> None:
    due, old = date(2024, 1, 1), event("administrative_sanction", date(2023, 1, 1))
    assert work_status(due, [old], TODAY) == "stalled"
    assert work_status(due, [event("release")], TODAY) == "in_progress"
    assert work_status(due, [old, event("release")], TODAY) == "in_progress"
    assert work_status(due, [old, event("stop_order")], TODAY) == "stalled"


def test_certificate_beats_stalled_and_stalled_beats_modified() -> None:
    old = date(2024, 1, 1)
    assert work_status(old, [event("completion_certificate", old)], TODAY) == "completed"
    assert work_status(old, [event("revised_order", old)], TODAY) == "stalled"


def test_twelve_months_back_clamps_to_month_end() -> None:
    assert months_before(date(2028, 2, 29), 12) == date(2027, 2, 28)
    assert months_before(date(2026, 1, 15), 12) == date(2025, 1, 15)
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)


def test_as_date() -> None:
    assert as_date("2026-03-01") == date(2026, 3, 1)
    assert as_date("1 March 2026") is None
    assert as_date(None) is None


def test_sanctioned_is_the_latest_sanction_or_revised_order() -> None:
    money = work_money(
        [
            event("administrative_sanction", date(2025, 1, 1), 100),
            event("revised_order", date(2026, 1, 1), 150),
            event("technical_sanction", date(2025, 6, 1), 120),
        ]
    )
    assert money.sanctioned_paise == 150
    assert work_money([event("release", None, 5)]).sanctioned_paise is None


def test_released_and_spent_sum_the_transactions() -> None:
    money = work_money(
        [
            event("release", date(2025, 1, 1), 30),
            event("release", date(2025, 2, 1), 20),
            event("running_bill", date(2025, 3, 1), 10),
            event("final_bill", date(2025, 4, 1), 5),
            event("other_payment", date(2025, 5, 1), None),
        ]
    )
    assert (money.released_paise, money.spent_paise) == (50, 15)


def test_latest_cumulative_snapshot_wins_over_the_sum() -> None:
    money = work_money(
        [
            event("release", date(2025, 1, 1), 30),
            event("release", date(2025, 2, 1), 40, "cumulative"),
            event("release", date(2025, 3, 1), 70, "cumulative"),
        ]
    )
    assert money.released_paise == 70


def test_no_money_gives_none_not_zero() -> None:
    money = work_money([event("administrative_sanction", date(2025, 1, 1), None)])
    assert (money.sanctioned_paise, money.released_paise, money.spent_paise) == (None, None, None)
    assert money.spent_pct_of_released is None


def test_spent_share_of_released_one_decimal_half_up() -> None:
    assert pct_of(1, 8) == Decimal("12.5")
    assert pct_of(1, 3) == Decimal("33.3")
    assert pct_of(1, 16) == Decimal("6.3")  # 6.25 is a tie: rounds up
    assert pct_of(5, 800) == Decimal("0.6")
    assert pct_of(5, 0) is None
    assert pct_of(None, 10) is None
    assert pct_of(150, 100) == Decimal("150.0")  # spending above releases is shown, not hidden


def test_sum_known() -> None:
    assert sum_known([1, None, 2]) == 3
    assert sum_known([None, None]) is None
    assert sum_known([]) is None
