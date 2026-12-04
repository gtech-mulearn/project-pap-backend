"""Promise status rule, without a database (planted cases)."""

from __future__ import annotations

from pap.api.promises.helpers import Evidence, promise_status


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
    assert promise_status([Evidence("stalled"), Evidence("modified")]) == "modified"


def test_cancellation_beats_everything() -> None:
    both = [Evidence("completed", "cancellation"), Evidence(None, "completion_report")]
    assert promise_status(both) == "dropped"
