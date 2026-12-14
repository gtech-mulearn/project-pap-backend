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
    assert (found.state_code, found.language, found.version) == ("kl", "ml", "2.0")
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


def test_a_skipped_row_takes_the_rows_that_point_at_it(tmp_path: Path) -> None:
    found = _read(tmp_path, _set("Works", 0, source_ref=None))
    assert found.ok("Work money") == []
    assert any("WORK-0001" in i for i in _issues(found, "skip"))


def test_latin_letters_in_a_local_name_are_left_out_with_a_warning(tmp_path: Path) -> None:
    found = _read(tmp_path, _set("Seats", 0, name_local="Testac"))
    seat = found.ok("Seats")[0]
    assert seat.get("name_local") is None
    assert any("English letters" in i for i in _issues(found, "warn"))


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
