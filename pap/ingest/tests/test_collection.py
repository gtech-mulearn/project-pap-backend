"""The collection template loader (v2): checks, planted errors, loading and re-loading."""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from pap.ingest import text
from pap.ingest.collection import values
from pap.ingest.collection.reader import Collection, read_collection
from pap.ingest.collection.spec import load_spec
from pap.ingest.tests import collection_factory as factory

AC77 = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"
ELECTION = "pap-election:eci/kl/2031-04/ac-general"


def _read(
    tmp_path: Path, change: Callable[[factory.Rows], None] | None = None, **kw: Any
) -> Collection:
    data = factory.rows()
    if change:
        change(data)
    return read_collection(factory.write(tmp_path / "c.xlsx", data, **kw))


def _issues(found: Collection, level: str) -> list[str]:
    return [str(i) for i in found.issues if i.level == level]


# ---------------------------------------------------------------- the spec


def test_spec_holds_every_tab_of_the_template() -> None:
    spec = load_spec()
    assert spec.template_id == "pap.collection"
    assert len(spec.tabs) == 39
    assert spec.tabs["Candidates"].column("votes_evm").kind == "Whole number"
    assert spec.code("seat_type", "Assembly seat (MLA)") == "ac"
    assert spec.code("seat_type", "ac") == "ac"  # the stored code is accepted too


# ---------------------------------------------------------------- reading


def test_clean_workbook_has_nothing_to_skip(tmp_path: Path) -> None:
    found = _read(tmp_path)
    assert (found.state_code, found.language, found.version) == ("kl", "ml", "2.1")
    assert _issues(found, "reject") == []
    assert _issues(found, "skip") == []
    assert len(found.ok("Candidates")) == 2
    assert found.ok("Seats")[0].get("seat_type") == "ac"
    assert found.ok("Works")[0].get("ward_numbers") == [3]
    assert found.ok("Work money")[0].get("amount") == 500000000  # paise


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"template_id": "something.else"}, "template_id"),
        ({"version": "1.4"}, "not supported"),
        ({"state": None}, "choose your state"),
        ({"language": "Klingon"}, "local language"),
    ],
)
def test_file_level_problems_reject_the_whole_file(
    tmp_path: Path, kw: dict[str, Any], message: str
) -> None:
    found = _read(tmp_path, **kw)
    assert found.rejected
    assert any(message in i for i in _issues(found, "reject")), found.issues


def _set(tab: str, index: int, **values: Any) -> Callable[[factory.Rows], None]:
    def change(data: factory.Rows) -> None:
        data[tab][index].update(values)

    return change


@pytest.mark.parametrize(
    ("change", "tab", "message"),
    [
        # Personal data is never stored.
        (_set("Seats", 0, note="call 9876543210"), "Seats", "phone number"),
        # Money in words, not figures.
        (_set("Assets", 0, amount="35 lakh"), "Assets", "rupee amount"),
        # No source, no publish.
        (_set("Works", 0, source_ref=None), "Works", "required cell is empty"),
        (_set("Works", 0, source_ref="SRC-9999"), "Works", "does not exist"),
        # End before start.
        (_set("Representatives", 0, end_on=date(2030, 1, 1)), "Representatives", "before start_on"),
        # A value that is not in its list.
        (_set("Seats", 0, seat_type="Rajya Sabha"), "Seats", "not in the seat_type list"),
        # A row that points at a missing row.
        (_set("Candidates", 0, contest_ref="RES-9999"), "Candidates", "does not exist"),
    ],
)
def test_planted_errors_skip_the_row(
    tmp_path: Path, change: Callable[[factory.Rows], None], tab: str, message: str
) -> None:
    found = _read(tmp_path, change)
    skips = [i for i in found.issues if i.level == "skip" and i.tab == tab]
    assert any(message in i.message for i in skips), found.issues
    assert not found.rejected  # the other rows still load


@pytest.mark.parametrize("column", ["assembly_seat", "is_multi_seat"])
def test_a_work_without_its_place_or_seat_flag_loads_with_a_warning(
    tmp_path: Path, column: str
) -> None:
    """The owner's rule for uploads (14 December 2026): warn and load, never refuse the row.
    The work then waits on GET /works?place=none until its place is found (issue #106)."""
    found = _read(tmp_path, _set("Works", 0, **{column: None}))
    assert found.ok("Works")
    warned = [i for i in found.issues if i.tab == "Works" and i.column == column]
    assert [i.level for i in warned] == ["warn"] and "loaded without" in warned[0].message


def test_a_skipped_row_takes_the_rows_that_point_at_it(tmp_path: Path) -> None:
    found = _read(tmp_path, _set("Works", 0, source_ref=None))
    assert found.ok("Work money") == []
    assert any("WORK-0001" in i for i in _issues(found, "skip"))


def test_latin_letters_in_a_local_name_are_left_out_with_a_warning(tmp_path: Path) -> None:
    found = _read(tmp_path, _set("Seats", 0, name_local="Testac"))
    seat = found.ok("Seats")[0]
    assert seat.get("name_local") is None
    assert any("English letters" in i for i in _issues(found, "warn"))


def test_a_malayalam_name_in_an_english_cell_is_refused(tmp_path: Path) -> None:
    name = "\u0d05\u0d2c\u0d4d\u0d26\u0d41\u0d33\u0d4d\u200d \u0d38\u0d32\u0d3e\u0d02"
    found = _read(tmp_path, _set("Representatives", 0, name_en=name))
    assert any("has no English letters" in i for i in _issues(found, "skip"))
    assert all(row.get("name_en") != name for row in found.ok("Representatives"))
    # A mixed text keeps its English part, and a number alone is not a wrong script.
    assert values.english_problem(f"Road at {name}") is None
    assert values.english_problem("12") is None


def test_a_name_without_english_letters_gets_its_own_address() -> None:
    malayalam = "\u0d38\u0d32\u0d3e\u0d02"
    assert text.slug_of("Abdul Salam", "pap-person:01a2") == "abdul-salam"
    assert text.slug_of(malayalam, "pap-person:01a2") == "pap-person-01a2"
    assert text.slug_of(None, "pap-person:01a2") == "pap-person-01a2"


def test_missing_descriptive_value_loads_with_a_warning(tmp_path: Path) -> None:
    found = _read(tmp_path, _set("Sources", 0, document_on=None))
    assert len(found.ok("Sources")) == 5
    assert any("required by the template but empty" in i for i in _issues(found, "warn"))


def test_the_same_thing_twice_in_one_file_loads_once(tmp_path: Path) -> None:
    def twice(data: factory.Rows) -> None:
        data["Seats"].append({**data["Seats"][0], "row_ref": "SEAT-0003"})

    found = _read(tmp_path, twice)
    assert len(found.ok("Seats")) == 2
    assert any("same as row" in i for i in _issues(found, "skip"))


def test_votes_that_do_not_add_up_are_reported(tmp_path: Path) -> None:
    found = _read(tmp_path, _set("Candidates", 0, stated_votes_total=999))
    assert any("stated total is 999" in i for i in _issues(found, "warn"))
    found = _read(tmp_path, _set("Seat results", 0, stated_total_polled=9999))
    assert any("do not match the stated total polled 9999" in i for i in _issues(found, "warn"))


# ---------------------------------------------------------------- loading


def _count(query: str, *params: Any) -> int:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
    return int(row[0]) if row else 0


def _value(query: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
    return row[0] if row else None


def _load(path: Path, *args: str) -> str:
    out = io.StringIO()
    call_command("load_collection", str(path), *args, stdout=out)
    return out.getvalue()


def _totals() -> tuple[int, int]:
    return _count("SELECT count(*) FROM entity"), _count("SELECT count(*) FROM claim")


@pytest.mark.db
@pytest.mark.django_db
def test_check_only_writes_nothing(tmp_path: Path) -> None:
    before = _totals()
    output = _load(factory.write(tmp_path / "c.xlsx"), "--check")
    assert "rolled back" in output
    assert _totals() == before


@pytest.mark.db
@pytest.mark.django_db
def test_load_then_reload_adds_nothing(tmp_path: Path) -> None:
    path = factory.write(tmp_path / "c.xlsx")
    first = _load(path)
    assert "uploading the same file again adds nothing" in first
    after_first = _totals()
    second = _load(path)
    assert _totals() == after_first
    assert "Added to the database: nothing" in second
    assert "loaded on" in second  # the same file is recognised


@pytest.mark.db
@pytest.mark.django_db
def test_loaded_records(tmp_path: Path) -> None:
    _load(factory.write(tmp_path / "c.xlsx"))
    # The seat, with both names and its Lok Sabha seat.
    assert _value("SELECT name->>'ml' FROM place_current WHERE public_id = %s", AC77) == "ടെസ്റ്റ്"
    assert _value(
        "SELECT p.public_id FROM place_current s JOIN place_current p ON p.entity_id = "
        "s.parent_pc_id "
        "WHERE s.public_id = %s",
        AC77,
    ).endswith("pc:12")
    # Two candidacies; the winner is the one the member list names, not the most votes.
    contest = f"pap-contest:eci/kl/2031-04/ac-general#{AC77}"
    assert (
        _count(
            "SELECT count(*) FROM candidacy c JOIN entity e ON e.id = c.contest_id WHERE "
            "e.public_id = %s",
            contest,
        )
        == 2
    )
    assert (
        _count("SELECT count(*) FROM claim WHERE field_key = 'result' AND value = '\"won\"'") == 1
    )
    # One person holds the MLA seat and the minister's post.
    assert (
        _count(
            "SELECT count(DISTINCT person_id) FROM office_term_current WHERE start_on >= "
            "'2031-05-10'"
        )
        == 1
    )
    assert _count("SELECT count(*) FROM office_term_current WHERE start_on >= '2031-05-10'") == 2
    assert (
        _count("SELECT count(*) FROM person_current WHERE name->>'en' = 'Test Candidate One'") == 1
    )
    # The work, its two money steps and its places (seat, local body, ward).
    assert _count("SELECT count(*) FROM work_current WHERE project_reference = 'TST-1/2025'") == 1
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'money_event'") == 2
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'work_place'") == 3
    assert (
        _value(
            "SELECT allocated_paise FROM fund_position_current WHERE statement_key LIKE "
            "'collection/%%'"
        )
        == 5000000000
    )
    # The upload is recorded.
    assert (
        _value(
            "SELECT workflow_state_code FROM import_batch WHERE batch_key LIKE 'pap.collection:%%'"
        )
        == "accepted"
    )


@pytest.mark.db
@pytest.mark.django_db
def test_an_unknown_place_skips_only_that_row(tmp_path: Path) -> None:
    data = factory.rows()
    data["Fund totals"][0]["recipient"] = "55 Nowhere"
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "Fund totals" in output and "55 Nowhere" in output
    assert (
        _count(
            "SELECT count(*) FROM fund_position_current WHERE statement_key LIKE 'collection/%%'"
        )
        == 0
    )
    assert _count("SELECT count(*) FROM work_current WHERE project_reference = 'TST-1/2025'") == 1


@pytest.mark.db
@pytest.mark.django_db
def test_a_changed_value_supersedes_and_keeps_history(tmp_path: Path) -> None:
    _load(factory.write(tmp_path / "a.xlsx"))
    data = factory.rows()
    data["Seat results"][0]["electors"] = 1001
    _load(factory.write(tmp_path / "b.xlsx", data))
    values = _value(
        "SELECT array_agg(value::text ORDER BY chain_seq) FROM claim WHERE field_key = 'electors' "
        "AND entity_id = (SELECT id FROM entity WHERE public_id = %s)",
        f"pap-contest:eci/kl/2031-04/ac-general#{AC77}",
    )
    assert values == ["1000", "1001"]


@pytest.mark.db
@pytest.mark.django_db
def test_rejected_file_writes_nothing(tmp_path: Path) -> None:
    before = _totals()
    with pytest.raises(CommandError, match="rejected"):
        _load(factory.write(tmp_path / "c.xlsx", state=None))
    assert _totals() == before


@pytest.mark.parametrize("state", ["Kerala", "Keralam"])
def test_both_names_of_the_state_are_accepted(tmp_path: Path, state: str) -> None:
    """The state was renamed on 25 Aug 2026; sheets made before that say Kerala."""
    found = read_collection(factory.write(tmp_path / "c.xlsx", state=state))
    assert found.state_code == "kl"


# ---------------------------------------------------------------- review fixes


@pytest.mark.db
@pytest.mark.django_db
def test_a_skipped_row_leaves_nothing_behind_for_later_rows(tmp_path: Path) -> None:
    data = factory.rows()
    # A second member for the same seat and term: the post is held, so the row is skipped.
    taken = factory._rep("REP-0003", "mla", None, date(2031, 5, 11), "General election")
    # The same new name as a minister: must not reuse the person the skipped row made.
    minister = factory._rep("REP-0004", "Minister", "Minister for Ports", date(2031, 5, 20), None)
    for row in (taken, minister):
        row.update(name_en="Someone Else", name_local="മറ്റൊരാൾ")
    data["Representatives"] += [taken, minister]
    output = _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    assert "already held" in output
    assert "could not be stored" not in output
    assert _count("SELECT count(*) FROM person_current WHERE name->>'en' = 'Someone Else'") == 1
    assert (
        _count(
            "SELECT count(*) FROM office_term_current WHERE portfolio->>'en' = %s",
            "Minister for Ports",
        )
        == 1
    )


@pytest.mark.db
@pytest.mark.django_db
def test_rti_request_with_empty_values_is_not_duplicated(tmp_path: Path) -> None:
    data = factory.rows()
    # Topic and office identify the request (the reader skips a row without them); the
    # other values may be empty and must not make a second request on a re-upload.
    data["RTI requests"] = [
        {
            "row_ref": "RTI-0001",
            "rti_letter": "T1",
            "topic": "Works",
            "office": "Testtown Municipality office",
            "place": "Testtown Municipality",
            "filed_on": date(2031, 6, 1),
            "state": "Sent",
        }
    ]
    path = factory.write(tmp_path / "c.xlsx", data)
    _load(path)
    _load(path)
    assert _count("SELECT count(*) FROM rti_request") == 1


@pytest.mark.db
@pytest.mark.django_db
def test_corrections_supersede_instead_of_adding_records(tmp_path: Path) -> None:
    data = factory.rows()
    data["Works"][0]["order_reference"] = None
    _load(factory.write(tmp_path / "a.xlsx", data))
    works, events, manifestos = (
        _count("SELECT count(*) FROM entity WHERE entity_type_code = %s", kind)
        for kind in ("work", "money_event", "manifesto")
    )
    data["Works"][0]["title_en"] = "Test road to the market, corrected"
    data["Work money"][1]["amount"] = 1000000
    data["Manifestos"][0]["title"] = "Test Party Alpha manifesto 2031"
    _load(factory.write(tmp_path / "b.xlsx", data))
    data["Works"][0]["order_reference"] = "TST-1/2025"  # the order number found later
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'work'") == works
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'money_event'") == events
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'manifesto'") == manifestos
    amounts = _value(
        "SELECT array_agg(value::text ORDER BY chain_seq) FROM claim "
        "WHERE field_key = 'amount_paise' AND value IN ('200000000', '100000000')"
    )
    assert amounts == ["200000000", "100000000"]  # the old amount stays in history


@pytest.mark.db
@pytest.mark.django_db
def test_a_ward_number_is_not_matched_across_delimitations(tmp_path: Path) -> None:
    data = factory.rows()
    older = dict(data["Wards"][0], row_ref="WARD-0002", delimitation_year=2015, name_en="Old Ward")
    data["Wards"].append(older)
    output = _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    assert "more than one delimitation (2015, 2025)" in output
    # The work keeps its seat and local body, but no ward: the number is ambiguous.
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'work_place'") == 2


@pytest.mark.db
@pytest.mark.django_db
def test_a_namesake_at_the_same_place_goes_to_the_merge_queue(tmp_path: Path) -> None:
    data = factory.rows()
    later = factory._rep("REP-0003", "mla", None, date(2036, 5, 10), None)
    later.update(name_en="Test Candidate Two", name_local="ടെസ്റ്റ് രണ്ട്", legislature_term_ref=None)
    data["Representatives"].append(later)
    output = _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    assert "sent to the merge queue" in output
    assert "no new duplicate records" in output
    assert (
        _count("SELECT count(*) FROM person_current WHERE name->>'en' = 'Test Candidate Two'") == 2
    )
    assert (
        _count("SELECT count(*) FROM merge_queue_item WHERE 'same_place' = ANY(match_signal_codes)")
        == 1
    )


@pytest.mark.db
@pytest.mark.django_db
def test_a_candidate_loaded_under_an_older_key_is_found_on_the_same_ballot(
    tmp_path: Path,
) -> None:
    """An earlier load kept the title in the name and in the key ("Advocate A.m.ariff");
    the sheet gives the name without it. The one candidate of that name on the same ballot
    is the same candidacy: no second person, nothing for the merge queue."""
    _load(factory.write(tmp_path / "a.xlsx"))
    with connection.cursor() as cursor:
        # Stand in for a row an older load wrote. Since alter 0019 a mapping can only be
        # retired, never rewritten, so the guard is switched off for this one statement (the
        # test's transaction is rolled back, the trigger with it).
        cursor.execute("ALTER TABLE external_id DISABLE TRIGGER external_id_retire_only")
        cursor.execute(
            "UPDATE external_id SET external_key = 'ac-77:advocate test candidate one' "
            "WHERE system_code = 'eci_result_row' AND external_key = 'ac-77:test candidate one'"
        )
        cursor.execute("ALTER TABLE external_id ENABLE TRIGGER external_id_retire_only")
    people = _count("SELECT count(*) FROM entity WHERE entity_type_code = 'person'")
    data = factory.rows()
    data["Candidates"][0]["ballot_name_en"] = "Adv, Test Candidate One"
    output = _load(factory.write(tmp_path / "b.xlsx", data), "--all")
    assert "no new duplicate records" in output
    assert _count("SELECT count(*) FROM entity WHERE entity_type_code = 'person'") == people
    assert _count("SELECT count(*) FROM merge_queue_item") == 0


@pytest.mark.db
@pytest.mark.django_db
def test_a_link_only_source_stays_link_only(tmp_path: Path) -> None:
    _load(factory.write(tmp_path / "a.xlsx"))
    data = factory.rows()
    data["Sources"][2]["link_only"] = "Yes"
    output = _load(factory.write(tmp_path / "b.xlsx", data), "--all")
    assert "now link-only" in output
    data["Work money"][1]["amount"] = 1000000  # a new claim cited to it
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert (
        _value(
            "SELECT publishable FROM claim WHERE field_key = 'amount_paise' AND value = '100000000'"
        )
        is False
    )
    data["Sources"][2]["link_only"] = "No"  # never loosened by a later file
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert _count("SELECT count(*) FROM source_record WHERE publishable = false") >= 1


@pytest.mark.db
@pytest.mark.django_db
def test_a_loader_bug_stops_the_upload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from pap.ingest.collection.importer import CollectionImporter

    def broken(self: CollectionImporter, row: Any) -> None:
        raise TypeError("a bug")

    monkeypatch.setattr(CollectionImporter, "w_fund_total", broken)
    before = _totals()
    with pytest.raises(TypeError):
        _load(factory.write(tmp_path / "c.xlsx"))
    assert _totals() == before


@pytest.mark.db
@pytest.mark.django_db
def test_a_check_run_copies_no_photo(tmp_path: Path) -> None:
    photos, media = tmp_path / "photos", tmp_path / "media"
    photos.mkdir()
    (photos / "test candidate one.png").write_bytes(b"\x89PNG\r\n\x1a\n fake")
    data = factory.rows()
    data["Photos"] = [
        {
            "row_ref": "PHOTO-0001",
            "subject_type": "Person",
            "subject": "REP-0001",
            "file_name": "Test Candidate One",
            "image_role": "Portrait",
            "credit": "Test Office",
            "licence": "CC0",
            "alt_en": "Portrait of Test Candidate One",
            "alt_local": "ടെസ്റ്റ് ഒന്ന്",
            "source_ref": "SRC-0002",
        }
    ]
    path = factory.write(tmp_path / "c.xlsx", data)
    output = _load(path, "--check", "--photos", str(photos), "--media-dir", str(media))
    assert "Photos" in output and "rolled back" in output
    assert not media.exists() or not any(media.iterdir())


@pytest.mark.db
@pytest.mark.django_db
def test_a_blank_party_is_not_on_record_and_independent_is_a_claim(tmp_path: Path) -> None:
    """Issue #48: a blank cell used to be stored as "independent"."""
    data = factory.rows()
    data["Candidates"][0]["party"] = None
    data["Representatives"][0]["party"] = None
    _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    # Only candidate two ("Independent" in the sheet) and the minister (TPA) have a party claim.
    assert (
        _count(
            "SELECT count(*) FROM claim WHERE field_key = 'party_id' AND value #>> '{}' = %s",
            "independent",
        )
        == 1
    )
    assert _count("SELECT count(*) FROM claim WHERE field_key = 'party_id'") == 2


@pytest.mark.db
@pytest.mark.django_db
def test_a_government_office_is_never_the_portfolio_of_a_seat(tmp_path: Path) -> None:
    """Issue #34: "Chief Minister (...)" belongs to that office, not to the MLA term."""
    data = factory.rows()
    data["Representatives"][0]["portfolio"] = "Chief Minister (Finance)"
    output = _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    assert "is a government office, not part of the seat" in output
    assert (
        _count("SELECT count(*) FROM claim WHERE field_key = 'portfolio.en'") == 1
    )  # the minister's own


@pytest.mark.db
@pytest.mark.django_db
def test_one_malayalam_name_under_two_english_spellings_goes_to_the_merge_queue(
    tmp_path: Path,
) -> None:
    """Issue #64: "P Rajeev" and "P Rajeeve" are one Malayalam name; an editor decides."""
    data = factory.rows()
    later = factory._rep("REP-0003", "mla", None, date(2036, 5, 10), None)
    later.update(name_en="Test Kandidate Too", name_local="ടെസ്റ്റ്  രണ്ട്.", legislature_term_ref=None)
    data["Representatives"].append(later)
    output = _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    assert "sent to the merge queue" in output
    assert (
        _count(
            "SELECT count(*) FROM merge_queue_item "
            "WHERE match_signal_codes = ARRAY['same_local_name', 'same_place']"
        )
        == 1
    )


@pytest.mark.db
@pytest.mark.django_db
def test_names_are_stored_with_even_spacing(tmp_path: Path) -> None:
    """Issue #55: "( alias )" and "N . Ravi"."""
    data = factory.rows()
    data["Candidates"][1]["ballot_name_en"] = "Test  Candidate ( Two )"
    data["Representatives"][0]["name_local"] = "ടെസ്റ്റ് ( എൻ . ഒന്ന് )"
    data["Representatives"][1]["name_local"] = "ടെസ്റ്റ് ( എൻ . ഒന്ന് )"
    _load(factory.write(tmp_path / "c.xlsx", data), "--all")
    query = "SELECT count(*) FROM person_current WHERE name->>%s = %s"
    assert _count(query, "en", "Test Candidate (Two)") == 1
    assert _count(query, "ml", "ടെസ്റ്റ് (എൻ. ഒന്ന്)") == 1
