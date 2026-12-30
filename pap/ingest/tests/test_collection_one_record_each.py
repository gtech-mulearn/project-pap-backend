"""One record per real thing when rows share an identifier or the console changed a record:
works sanctioned by one order, a corrected seat, successors in one House term, withdrawn
terms, merged people, evidence for several works, and RTI requests staff moved on."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.db import connection

from pap.api.tests import pages
from pap.ingest.collection import checks
from pap.ingest.ledger import Ledger
from pap.ingest.tests import collection_factory as factory
from pap.ingest.tests.test_collection_reload_gaps import AC77, _load, _rows, _value
from pap.shared.constants import WITHDRAWN
from pap.staff import merges
from pap.staff.edits import Editor

pytestmark = [pytest.mark.db, pytest.mark.django_db]

WORKS = "SELECT title->>'en', public_id FROM work_current ORDER BY 1"
HOLDERS = (
    "SELECT pc.name->>'en', o.start_on, t.term_key FROM office_term_current o "
    "JOIN office_term t ON t.id = o.entity_id JOIN post p ON p.id = t.post_id "
    "JOIN person_current pc ON pc.entity_id = o.person_id WHERE p.role_code = 'mla' "
    "ORDER BY o.start_on"
)


def _live_places(title: str) -> set[str]:
    """The places a work is linked to, without withdrawn links."""
    rows = _rows(
        "SELECT p.public_id, (SELECT c.value = 'true'::jsonb FROM claim c WHERE c.entity_id = l.id "
        "AND c.field_key = %s ORDER BY c.valid_from DESC, c.chain_seq DESC LIMIT 1) "
        "FROM work_place l JOIN work_current w ON w.entity_id = l.work_id "
        "JOIN entity p ON p.id = l.place_id WHERE w.title->>'en' = %s",
        WITHDRAWN,
        title,
    )
    return {str(place) for place, gone in rows if not gone}


def _adds_nothing(path: Path, data: factory.Rows) -> None:
    assert "adds nothing" in _load(factory.write(path, data))


def _second_seat(data: factory.Rows) -> None:
    data["Seats"].append(
        {**data["Seats"][0], "row_ref": "SEAT-0003", "eci_number": 78, "name_en": "Otherac"}
    )


def test_works_of_one_order_are_separate_and_keep_their_ids(tmp_path: Path) -> None:
    data = factory.rows()
    _load(factory.write(tmp_path / "a.xlsx", data))
    [(_, first_id)] = _rows(WORKS)
    second = {**data["Works"][0], "row_ref": "WORK-0002", "title_en": "Test bridge"}
    data["Works"].insert(0, second)  # above the work that is loaded already
    _load(factory.write(tmp_path / "b.xlsx", data))
    works = dict(_rows(WORKS))
    assert set(works) == {"Test bridge", "Test road to the market"}
    assert works["Test road to the market"] == first_id
    _adds_nothing(tmp_path / "c.xlsx", data)
    data["Works"].reverse()  # the order of the rows does not matter
    _adds_nothing(tmp_path / "d.xlsx", data)
    del data["Works"][0]  # the new work alone is still itself
    data["Work money"] = []
    _load(factory.write(tmp_path / "e.xlsx", data))
    assert dict(_rows(WORKS)) == works


def test_a_corrected_seat_moves_the_work(tmp_path: Path) -> None:
    data = factory.rows()
    _second_seat(data)
    data["Works"][0]["order_reference"] = None
    title = data["Works"][0]["title_en"]
    _load(factory.write(tmp_path / "a.xlsx", data))
    works = _rows(WORKS)
    assert AC77 in _live_places(title)
    data["Works"][0]["assembly_seat"] = "78 Otherac"
    _load(factory.write(tmp_path / "b.xlsx", data))
    assert _rows(WORKS) == works  # the same work, not a second one
    places = _live_places(title)
    assert AC77 not in places and AC77.replace("ac:77", "ac:78") in places
    _adds_nothing(tmp_path / "c.xlsx", data)
    data["Works"][0]["assembly_seat"] = "77 Testac"  # it was right the first time
    _load(factory.write(tmp_path / "d.xlsx", data))
    places = _live_places(title)
    assert AC77 in places and AC77.replace("ac:77", "ac:78") not in places


def _successor(data: factory.Rows, start: date, kind: str = "General election") -> None:
    data["Representatives"][0].update(end_on=date(2032, 1, 2), end_kind="Resigned")
    data["Representatives"].append(
        {
            **data["Representatives"][0],
            "row_ref": "REP-0003",
            "name_en": "Test Winner Three",
            "name_local": "ടെസ്റ്റ് മൂന്ന്",
            "start_on": start,
            "start_kind": kind,
            "end_on": None,
            "end_kind": None,
        }
    )


def test_a_successor_in_the_same_house_term_is_loaded(tmp_path: Path) -> None:
    data = factory.rows()
    _successor(data, date(2032, 1, 2))
    assert "already held" not in _load(factory.write(tmp_path / "a.xlsx", data))
    assert _rows(HOLDERS) == [
        ("Test Candidate One", date(2031, 5, 10), "2031"),
        ("Test Winner Three", date(2032, 1, 2), "2031@2032-01-02"),
    ]
    _adds_nothing(tmp_path / "b.xlsx", data)


def test_a_second_holder_at_the_same_time_is_still_refused(tmp_path: Path) -> None:
    data = factory.rows()
    _successor(data, date(2031, 9, 1))  # the first holder left only in January 2032
    assert "already held" in _load(factory.write(tmp_path / "a.xlsx", data))
    assert len(_rows(HOLDERS)) == 1


def test_a_withdrawn_term_does_not_hold_the_post(tmp_path: Path) -> None:
    data = factory.rows()
    _load(factory.write(tmp_path / "a.xlsx", data))
    term = _value("SELECT entity_id FROM office_term_current WHERE public_id LIKE '%%#mla@%%'")
    with connection.cursor() as cursor:
        editor = Editor(cursor, connection.connection)
        editor.withdraw(editor.find(str(term)), {"reason": "Recorded for the wrong person."})
    # The wrong person's row changes nothing: staff withdrew it.
    _load(factory.write(tmp_path / "b.xlsx", data))
    assert _rows(HOLDERS) == []
    data["Representatives"][0].update(name_en="Test Right Person", name_local="ടെസ്റ്റ് ശരി")
    assert "already held" not in _load(factory.write(tmp_path / "c.xlsx", data))
    assert [name for name, _, _ in _rows(HOLDERS)] == ["Test Right Person"]
    _adds_nothing(tmp_path / "d.xlsx", data)


def test_a_merged_person_keeps_their_term_on_a_reload(tmp_path: Path) -> None:
    data = pages.rows()
    _load(factory.write(tmp_path / "a.xlsx", data))
    people = _rows("SELECT name->>'en', public_id FROM person_current")
    ids = dict(people)  # two people are named Test Councillor Three: one of them
    with connection.cursor() as cursor:
        merges.merge(
            Editor(cursor, connection.connection),
            {
                "from_person_id": ids["Test Councillor Three"],
                "into_person_id": ids["Test Candidate Two"],
                "reason": "The same person.",
            },
        )
    output = _load(factory.write(tmp_path / "b.xlsx", data))
    assert "already held" not in output and "adds nothing" in output
    pages_now = {i for (i,) in _rows("SELECT public_id FROM person_current")}
    assert pages_now == {i for _, i in people} - {ids["Test Councillor Three"]}


def test_a_merged_candidate_is_not_added_again_on_a_reload(tmp_path: Path) -> None:
    data = pages.rows()
    _load(factory.write(tmp_path / "a.xlsx", data))
    ids = dict(_rows("SELECT name->>'en', public_id FROM person_current"))
    people = "SELECT public_id FROM entity WHERE entity_type_code = 'person' ORDER BY 1"
    before = _rows(people)
    with connection.cursor() as cursor:
        merges.merge(
            Editor(cursor, connection.connection),
            {
                "from_person_id": ids["Test Candidate Two"],
                "into_person_id": ids["Test Councillor Three"],
                "reason": "The same person.",
            },
        )
    shown = _rows("SELECT public_id FROM person_current ORDER BY 1")
    assert (ids["Test Candidate Two"],) not in shown
    _adds_nothing(tmp_path / "b.xlsx", data)
    assert _rows(people) == before
    assert _rows("SELECT public_id FROM person_current ORDER BY 1") == shown
    assert _value("SELECT count(*) FROM person_redirect") == 1


def test_one_document_is_evidence_for_two_works(tmp_path: Path) -> None:
    data = factory.rows()
    data["Works"].append(
        {**data["Works"][0], "row_ref": "WORK-0002", "title_en": "B", "order_reference": "TST-2"}
    )
    link = {
        "row_ref": "EV-0001",
        "promise_ref": "PROM-0001",
        "event_type": "Sanction",
        "event_on": date(2025, 6, 1),
        "project": "WORK-0001",
        "source_ref": "SRC-0003",
    }
    data["Evidence links"] = [link]
    first = _load(factory.write(tmp_path / "a.xlsx", data))
    ids = "SELECT e.public_id FROM evidence_link l JOIN entity e ON e.id = l.id ORDER BY 1"
    before = {i for (i,) in _rows(ids)}
    assert len(before) == 1, first
    data["Evidence links"].insert(0, {**link, "row_ref": "EV-0002", "project": "WORK-0002"})
    _load(factory.write(tmp_path / "b.xlsx", data))
    after = {i for (i,) in _rows(ids)}
    assert before < after and len(after) == 2
    assert _value("SELECT count(DISTINCT work_id) FROM evidence_link") == 2
    _adds_nothing(tmp_path / "c.xlsx", data)


def test_a_reload_never_moves_an_rti_request_back(tmp_path: Path) -> None:
    data = factory.rows()
    data["RTI requests"] = [
        {
            "row_ref": "RTI-0001",
            "place": "77 Testac",
            "topic": "Works",
            "office": "Test Office",
            "filed_on": date(2026, 1, 5),
            "rti_letter": "T1",
            "our_reference": "OUR-1",
            "state": "Sent",
        }
    ]
    output = _load(factory.write(tmp_path / "a.xlsx", data))
    assert _value("SELECT workflow_state_code FROM rti_request") == "filed", output
    with connection.cursor() as cursor:
        Ledger(cursor, connection.connection).act_as("staff_console")
        cursor.execute(
            "UPDATE rti_request SET workflow_state_code = 'replied', "
            "appeal_filed_on = '2026-02-01', request_text = '{\"en\": \"Full text\"}'"
        )
    data["RTI requests"][0]["our_reference"] = None
    _load(factory.write(tmp_path / "b.xlsx", data))
    assert _rows(
        "SELECT workflow_state_code, request_reference, appeal_filed_on, "
        "request_text->>'en' FROM rti_request"
    ) == [("replied", "OUR-1", date(2026, 2, 1), "Full text")]


def test_what_others_save_meanwhile_is_not_counted(tmp_path: Path) -> None:
    _load(factory.write(tmp_path / "a.xlsx"))
    with connection.cursor() as cursor:
        before = checks.counts(cursor, "kl")
        Ledger(cursor, connection.connection).act_as("staff_console")
        insert: Any = (
            "INSERT INTO entity (public_id, entity_type_code, state_code, created_at) "
            "VALUES (%s, 'person', 'kl', now() - %s::interval)"
        )
        cursor.execute(insert, ("pap-person:other", "1 second"))  # another transaction's
        assert checks.grown(before, checks.counts(cursor, "kl")) == {}
        cursor.execute(insert, ("pap-person:own", "0"))
        assert checks.grown(before, checks.counts(cursor, "kl")) == {"person": 1}


CANDIDATES = (
    "SELECT pc.name->>'en', count(o.entity_id) FROM candidacy c "
    "JOIN person_current pc ON pc.entity_id = c.person_id "
    "LEFT JOIN office_term_current o ON o.person_id = c.person_id GROUP BY 1, c.id ORDER BY 1"
)


def _members_first(tmp_path: Path, data: factory.Rows) -> None:
    """Load the members without the results, then everything."""
    early = {**data, "Seat results": [], "Candidates": [], "Affidavits": [], "Assets": []}
    _load(factory.write(tmp_path / "members.xlsx", early))
    assert _rows(CANDIDATES) == []
    _load(factory.write(tmp_path / "results.xlsx", data))
    _adds_nothing(tmp_path / "again.xlsx", data)


def _ward_results(data: factory.Rows) -> None:
    """The same member and candidates, in a ward election."""
    data["Elections"].append(
        {
            **data["Elections"][0],
            "row_ref": "ELEC-0002",
            "election": "Test local body 2030",
            "authority": "State Election Commission",
            "election_type": "Local body general election",
            "poll_on": date(2030, 12, 9),
            "count_on": date(2030, 12, 13),
        }
    )
    ward = {"ward_number": data["Wards"][0]["ward_number"]}
    body = data["Wards"][0]["local_body"]
    data["Seat results"][0].update(election="Test local body 2030", seat=body, **ward)
    data["Representatives"] = [
        {
            **data["Representatives"][0],
            "post": "Councillor",
            "place": body,
            **ward,
            "start_on": date(2030, 12, 21),
            "legislature_term_ref": None,
        }
    ]
    data["Profile links"], data["Affidavits"], data["Assets"] = [], [], []


def test_results_loaded_after_the_member_do_not_store_them_twice(tmp_path: Path) -> None:
    _members_first(tmp_path, factory.rows())
    assert _rows(CANDIDATES) == [("Test Candidate One", 2), ("Test Candidate Two", 0)]


def test_ward_results_loaded_after_the_member_do_not_store_them_twice(tmp_path: Path) -> None:
    data = factory.rows()
    _ward_results(data)
    _members_first(tmp_path, data)
    assert _rows(CANDIDATES) == [("Test Candidate One", 1), ("Test Candidate Two", 0)]


@pytest.mark.parametrize(
    "change",
    [
        {"start_kind": "By-election"},  # another vote put them there
        {"start_on": date(2030, 12, 1)},  # in office before the votes were counted
        {"name_en": "Test Winner Three", "name_local": "ടെസ്റ്റ് മൂന്ന്"},
    ],
)
def test_a_candidate_is_not_taken_for_a_member_this_vote_did_not_seat(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    data = factory.rows()
    _ward_results(data)
    data["Representatives"][0].update(change)
    _members_first(tmp_path, data)
    assert _rows(CANDIDATES) == [("Test Candidate One", 0), ("Test Candidate Two", 0)]


def test_two_candidates_of_one_name_are_never_taken_for_the_member(tmp_path: Path) -> None:
    data = factory.rows()
    _ward_results(data)
    data["Candidates"][1].update(ballot_name_en="Test Candidate One")
    _members_first(tmp_path, data)
    assert all(terms == 0 for _, terms in _rows(CANDIDATES))
