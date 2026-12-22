"""Fixes of 21 Dec 2026 found by reloading the team's sheet: corrections that moved a date
earlier, a by-election winner in the same House term, affidavit names in another form, fund
totals without a financial year, and works recommended but not sanctioned yet."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection

from pap.ingest.ledger import Ledger
from pap.ingest.tests import collection_factory as factory

AC77 = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"


def _load(path: Path, *args: str) -> str:
    out = io.StringIO()
    call_command("load_collection", str(path), *args, stdout=out)
    return out.getvalue()


def _value(query: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
    return row[0] if row else None


def _rows(query: str, *params: Any) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        return [tuple(r) for r in cursor.fetchall()]


MLA_STARTS = (
    "SELECT o.start_on FROM office_term_current o JOIN post p ON p.id = o.post_id "
    "WHERE p.role_code = 'mla' ORDER BY o.start_on"
)


@pytest.mark.db
@pytest.mark.django_db
def test_a_term_start_corrected_to_an_earlier_date_is_shown(tmp_path: Path) -> None:
    data = factory.rows()
    data["Representatives"][0]["start_on"] = date(2031, 5, 21)  # the first sitting
    _load(factory.write(tmp_path / "a.xlsx", data))
    assert [r[0] for r in _rows(MLA_STARTS)] == [date(2031, 5, 21)]
    data["Representatives"][0]["start_on"] = date(2031, 5, 10)  # corrected: House constituted
    _load(factory.write(tmp_path / "b.xlsx", data))
    assert [r[0] for r in _rows(MLA_STARTS)] == [date(2031, 5, 10)]
    # The old value stays in the history.
    history = _value(
        "SELECT array_agg(value #>> '{}' ORDER BY chain_seq) FROM claim c "
        "JOIN entity e ON e.id = c.entity_id WHERE e.entity_type_code = 'office_term' "
        "AND c.field_key = 'start_on' AND e.public_id LIKE '%%#mla@%%'"
    )
    assert history == ["2031-05-21", "2031-05-10"]


@pytest.mark.db
@pytest.mark.django_db
def test_a_person_renamed_later_keeps_the_newest_name(tmp_path: Path) -> None:
    """People are not fixed facts: a value dated earlier does not replace a later one."""
    _load(factory.write(tmp_path / "a.xlsx"))
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        person = _value(
            "SELECT entity_id FROM person_current WHERE name->>'en' = 'Test Candidate One'"
        )
        assert not ledger.keeps_date(person)
        term = _value("SELECT entity_id FROM office_term_current LIMIT 1")
        assert ledger.keeps_date(term)


@pytest.mark.db
@pytest.mark.django_db
def test_the_repair_restates_a_hidden_correction_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The sample sheet is set in 2031, and the ledger never dates a claim after today.
    clock = SimpleNamespace(localdate=lambda: date(2031, 6, 1))
    monkeypatch.setattr("pap.ingest.ledger.timezone", clock)
    data = factory.rows()
    data["Representatives"][0]["start_on"] = date(2031, 5, 21)
    _load(factory.write(tmp_path / "a.xlsx", data))
    # The behaviour before the fix: the correction keeps its own, earlier date.
    with monkeypatch.context() as before_the_fix:
        before_the_fix.setattr(Ledger, "keeps_date", lambda self, entity_id: False)
        data["Representatives"][0]["start_on"] = date(2031, 5, 10)
        _load(factory.write(tmp_path / "b.xlsx", data))
    assert [r[0] for r in _rows(MLA_STARTS)] == [date(2031, 5, 21)]  # hidden

    out = io.StringIO()
    call_command("repair_hidden_corrections", "--check", stdout=out)
    assert "start_on" in out.getvalue()
    assert [r[0] for r in _rows(MLA_STARTS)] == [date(2031, 5, 21)]  # --check wrote nothing

    call_command("repair_hidden_corrections", stdout=io.StringIO())
    assert [r[0] for r in _rows(MLA_STARTS)] == [date(2031, 5, 10)]
    again = io.StringIO()
    call_command("repair_hidden_corrections", stdout=again)
    assert "0 field(s) restated" in again.getvalue()


@pytest.mark.db
@pytest.mark.django_db
def test_a_by_election_winner_in_the_same_house_term_is_loaded(tmp_path: Path) -> None:
    data = factory.rows()
    data["Representatives"][0].update(end_on=date(2032, 1, 2), end_kind="Died")
    data["Representatives"].append(
        {
            **data["Representatives"][0],
            "row_ref": "REP-0003",
            "name_en": "Test Winner Three",
            "name_local": "ടെസ്റ്റ് മൂന്ന്",
            "start_on": date(2032, 6, 15),
            "start_kind": "By-election",
            "end_on": None,
            "end_kind": None,
        }
    )
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "already held" not in output
    holders = _rows(
        "SELECT pc.name->>'en', o.start_on, o.end_on FROM office_term_current o "
        "JOIN post p ON p.id = o.post_id JOIN person_current pc ON pc.entity_id = o.person_id "
        "WHERE p.role_code = 'mla' ORDER BY o.start_on"
    )
    assert holders == [
        ("Test Candidate One", date(2031, 5, 10), date(2032, 1, 2)),
        ("Test Winner Three", date(2032, 6, 15), None),
    ]
    assert _value("SELECT count(*) FROM office_term WHERE term_key = '2032'") == 1
    # Loading the same file again adds nothing.
    assert "adds nothing" in _load(factory.write(tmp_path / "d.xlsx", data))


def _affidavit_data(name: str, age: int) -> factory.Rows:
    data = factory.rows()
    data["Candidates"][1]["age"] = 70
    data["Affidavits"][0]["name_in_declaration"] = name
    data["Affidavits"][0]["age"] = age
    return data


AFFIDAVITS = "SELECT count(*) FROM affidavit"


@pytest.mark.db
@pytest.mark.django_db
def test_an_affidavit_name_in_another_form_is_matched_by_its_words_and_age(
    tmp_path: Path,
) -> None:
    # "CANDIDATE T." fits both ballot names; only Test Candidate One is 51.
    _load(factory.write(tmp_path / "c.xlsx", _affidavit_data("CANDIDATE T.", 51)))
    assert _value(AFFIDAVITS) == 1
    assert (
        _value(
            "SELECT pc.name->>'en' FROM affidavit a JOIN candidacy cd ON cd.id = a.candidacy_id "
            "JOIN person_current pc ON pc.entity_id = cd.person_id"
        )
        == "Test Candidate One"
    )


@pytest.mark.db
@pytest.mark.django_db
def test_an_affidavit_whose_age_fits_no_candidate_is_skipped(tmp_path: Path) -> None:
    output = _load(factory.write(tmp_path / "c.xlsx", _affidavit_data("CANDIDATE T.", 40)))
    assert _value(AFFIDAVITS) == 0
    assert "no single candidate named" in output


@pytest.mark.db
@pytest.mark.django_db
def test_an_affidavit_whose_name_fits_two_candidates_of_that_age_is_skipped(
    tmp_path: Path,
) -> None:
    data = _affidavit_data("CANDIDATE T.", 51)
    data["Candidates"][1]["age"] = 51
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert _value(AFFIDAVITS) == 0


FUNDS = (
    "SELECT financial_year_start, statement_as_of, statement_key FROM fund_position_current "
    "ORDER BY statement_as_of, statement_key"
)


@pytest.mark.db
@pytest.mark.django_db
def test_a_fund_total_without_a_year_takes_the_year_of_its_date(tmp_path: Path) -> None:
    data = factory.rows()
    data["Fund totals"][0].update(fy=None, as_of=date(2026, 12, 4))
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "Fund totals" in output
    [(year, as_of, _key)] = _rows(FUNDS)
    assert (year, as_of) == (2026, date(2026, 12, 4))
    data["Fund totals"][0]["as_of"] = date(2027, 2, 1)  # January to March: the year before
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert [r[0] for r in _rows(FUNDS)] == [2026, 2026]


@pytest.mark.db
@pytest.mark.django_db
def test_a_snapshot_stored_from_another_statement_is_not_added_again(tmp_path: Path) -> None:
    data = factory.rows()
    _load(factory.write(tmp_path / "a.xlsx", data))
    # The same snapshot again in a later upload, cited to another document.
    data["Sources"].append(factory._src("SRC-0006", "portal", "Fund portal, read again", "other"))
    data["Fund totals"][0]["source_ref"] = "SRC-0006"
    output = _load(factory.write(tmp_path / "b.xlsx", data))
    assert len(_rows(FUNDS)) == 1
    assert "already recorded" in output


@pytest.mark.db
@pytest.mark.django_db
def test_a_work_recommended_but_not_sanctioned_loads_without_a_year(tmp_path: Path) -> None:
    data = factory.rows()
    data["Works"].append(
        {
            "row_ref": "WORK-0002",
            "title_en": "Test bus shelter, recommended",
            "fund_scheme": "Test Special Development Fund",
            "assembly_seat": "77 Testac",
            "is_multi_seat": "No",
            "source_ref": "SRC-0003",
        }
    )
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "sanction_fy" in output  # warned, not skipped
    assert (
        _value(
            "SELECT count(*) FROM work_current WHERE sanction_financial_year_start IS NULL "
            "AND title->>'en' = 'Test bus shelter, recommended'"
        )
        == 1
    )
