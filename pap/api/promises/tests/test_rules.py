"""Promise status rule, without a database (planted cases)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pap.api.common.facts import EntityFacts
from pap.api.promises.helpers import Evidence, documented_quantity, link_evidence, promise_status


def test_nothing_linked_is_no_record() -> None:
    assert promise_status([]) == "no_record"


def test_a_link_without_a_finished_work_is_in_progress() -> None:
    assert promise_status([Evidence(None, "sanction_order")]) == "in_progress"
    assert promise_status([Evidence("in_progress")]) == "in_progress"


def test_a_link_alone_is_not_progress() -> None:
    """A link with no official evidence kind, to a work with no official record, proves nothing."""
    assert promise_status([Evidence("no_record")]) == "no_record"
    assert promise_status([Evidence(None, None)]) == "no_record"
    assert promise_status([Evidence("no_record", "sanction_order")]) == "in_progress"


def test_completed_needs_every_linked_work_completed() -> None:
    assert promise_status([Evidence("completed")]) == "completed"
    assert promise_status([Evidence("completed"), Evidence("completed")]) == "completed"
    assert promise_status([Evidence("completed"), Evidence("in_progress")]) == "in_progress"


def test_documents_without_a_work_do_not_block_completion() -> None:
    assert promise_status([Evidence("completed"), Evidence(None, "news")]) == "completed"


def test_an_official_completion_report_completes() -> None:
    assert promise_status([Evidence(None, "completion_report")]) == "completed"
    assert promise_status([Evidence("in_progress"), Evidence(None, "completion_report")]) == (
        "completed"
    )


def test_modified_and_stalled() -> None:
    assert promise_status([Evidence("modified")]) == "modified"
    assert promise_status([Evidence(None, "revised_order")]) == "modified"
    assert promise_status([Evidence("stalled")]) == "stalled"
    # The same order as works: stalled is checked before modified.
    assert promise_status([Evidence("stalled"), Evidence("modified")]) == "stalled"
    assert promise_status([Evidence("stalled", "revised_order")]) == "stalled"


def test_cancellation_beats_everything() -> None:
    both = [Evidence("completed", "cancellation"), Evidence(None, "completion_report")]
    assert promise_status(both) == "dropped"


def test_a_quantified_promise_stays_in_progress_below_its_target() -> None:
    report = Evidence(None, "completion_report", Decimal(120))
    assert promise_status([report], Decimal(500)) == "in_progress"
    assert promise_status([report]) == "completed"  # no target: the documents decide


def test_reaching_the_target_completes_a_quantified_promise() -> None:
    first = Evidence(None, "progress_report", Decimal(300))
    second = Evidence(None, "progress_report", Decimal(200))
    assert promise_status([first], Decimal(500)) == "in_progress"
    assert promise_status([first, second], Decimal(500)) == "completed"


def test_without_a_stated_figure_the_target_changes_nothing() -> None:
    assert promise_status([Evidence(None, "completion_report")], Decimal(500)) == "completed"
    assert promise_status([Evidence(None, "progress_report")], Decimal(500)) == "in_progress"


def test_dropped_stalled_and_modified_ignore_the_quantity() -> None:
    assert promise_status([Evidence(None, "cancellation", Decimal(900))], Decimal(500)) == (
        "dropped"
    )
    assert promise_status([Evidence("stalled", None, Decimal(900))], Decimal(500)) == "stalled"


def test_the_latest_running_total_wins_over_a_sum() -> None:
    older = Evidence(None, "progress_report", Decimal(100), True, date(2031, 1, 1))
    newer = Evidence(None, "progress_report", Decimal(250), True, date(2031, 6, 1))
    single = Evidence(None, "progress_report", Decimal(40))
    assert documented_quantity([newer, older, single]) == Decimal(250)
    assert documented_quantity([single, single]) == Decimal(80)
    assert documented_quantity([Evidence(None, "sanction")]) is None


def test_the_v2_event_type_names_the_kind() -> None:
    found = EntityFacts(facts={"event_type_code": "cancellation", "documented_quantity": 12})
    evidence = link_evidence(found, None)
    assert evidence.kind == "cancellation"
    assert evidence.quantity == Decimal(12)
    old = link_evidence(EntityFacts(facts={"evidence_kind_code": "sanction_order"}), None)
    assert old.kind == "sanction_order"
