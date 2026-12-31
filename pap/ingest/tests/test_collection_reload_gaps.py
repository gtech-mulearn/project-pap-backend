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
from pap.ingest.workbooks import SourceDef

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


def _by_election_data() -> factory.Rows:
    """The seat's member dies; the runner-up of the general election wins the by-election,
    and both terms name the House that the general election formed."""
    data = factory.rows()
    data["Representatives"][0].update(end_on=date(2032, 1, 2), end_kind="Died")
    data["Elections"].append(
        {
            **data["Elections"][0],
            "row_ref": "ELEC-0002",
            "election": "Test Assembly by-election 2032 (AC 77)",
            "election_type": "Assembly by-election",
            "poll_on": date(2032, 5, 31),
            "count_on": date(2032, 6, 3),
        }
    )
    data["Seat results"].append(
        {
            **data["Seat results"][0],
            "row_ref": "RES-0002",
            "election": "Test Assembly by-election 2032 (AC 77)",
        }
    )
    data["Candidates"].append(
        {
            **data["Candidates"][1],
            "row_ref": "CAND-0003",
            "contest_ref": "RES-0002",
            "ballot_name_en": "Test Winner Three",
            "name_local": "ടെസ്റ്റ് മൂന്ന്",
        }
    )
    data["Representatives"].append(
        {
            **data["Representatives"][0],
            "row_ref": "REP-0003",
            "name_en": "Test Winner Three",
            "name_local": "ടെസ്റ്റ് മൂന്ന്",
            "party": "Independent",
            "start_on": date(2032, 6, 15),
            "start_kind": "By-election",
            "end_on": None,
            "end_kind": None,
        }
    )
    return data


WINNERS = (
    "SELECT ec.election_type_code, pc.name->>'en' FROM claim c "
    "JOIN candidacy cd ON cd.id = c.entity_id JOIN contest ct ON ct.id = cd.contest_id "
    "JOIN election_current ec ON ec.entity_id = ct.election_id "
    "JOIN person_current pc ON pc.entity_id = cd.person_id "
    "WHERE c.field_key = 'result' AND c.value #>> '{}' = 'won' ORDER BY ec.count_on"
)


@pytest.mark.db
@pytest.mark.django_db
def test_a_by_election_winner_is_marked_won_in_the_by_election(tmp_path: Path) -> None:
    # The House term names the general election; the winner stood in the by-election.
    data = _by_election_data()
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert _rows(WINNERS) == [
        ("ac_general", "Test Candidate One"),
        ("ac_bye", "Test Winner Three"),
    ]
    assert "adds nothing" in _load(factory.write(tmp_path / "d.xlsx", data))


@pytest.mark.db
@pytest.mark.django_db
def test_a_by_election_without_its_results_marks_no_general_election_winner(
    tmp_path: Path,
) -> None:
    # The new member also stood in the general election, and the by-election is not on record.
    data = _by_election_data()
    for tab in ("Elections", "Seat results", "Candidates"):
        data[tab].pop()
    data["Representatives"][-1].update(name_en="Test Candidate Two", name_local="ടെസ്റ്റ് രണ്ട്")
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert _rows(WINNERS) == [("ac_general", "Test Candidate One")]
    assert "the result is not marked won" in output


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
    data["Sources"][3]["title"] = "Affidavit, AC 77 Testac"  # names no candidate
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


# ---------------------------------------------------------------- 23 Dec 2026: nothing left out


@pytest.mark.db
@pytest.mark.django_db
def test_an_affidavit_signed_with_initials_is_matched_by_its_source_title(tmp_path: Path) -> None:
    data = _affidavit_data("Test X Y", 51)  # fits no ballot name; the source names the candidate
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert _value(AFFIDAVITS) == 1
    assert _value("SELECT name_in_affidavit FROM affidavit_current") == "Test X Y"
    # Another age is another person, whatever the title says.
    data["Affidavits"][0].update(age=30, filed_on=date(2031, 3, 21))
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert _value(AFFIDAVITS) == 1


@pytest.mark.db
@pytest.mark.django_db
def test_two_payments_under_one_order_on_one_day_are_both_kept(tmp_path: Path) -> None:
    data = factory.rows()
    for key, amount in (("MON-0003", 1732240), ("MON-0004", 71489), ("MON-0005", 71489)):
        row = factory._money(key, "Other payment", date(2025, 9, 18), amount)
        data["Work money"].append({**row, "order_reference": "TST-1/2025"})
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    paid = _rows(
        "SELECT (c.value #>> '{}')::bigint FROM claim c JOIN money_event m ON m.id = c.entity_id "
        "WHERE c.field_key = 'amount_paise' AND m.event_key LIKE 'other_payment@%%' ORDER BY 1"
    )
    assert paid == [(7148900,), (173224000,)]  # the third row repeats the second
    assert "same as row" in output
    assert "uploading the same file again adds nothing" in output


WORKS = "SELECT count(*) FROM work"


@pytest.mark.db
@pytest.mark.django_db
def test_a_work_without_a_seat_loads_and_gets_its_seat_later(tmp_path: Path) -> None:
    data = factory.rows()
    data["Works"].append(
        {
            "row_ref": "WORK-0002",
            "title_en": "Test light at the junction",
            "fund_scheme": "Test Special Development Fund",
            "source_ref": "SRC-0003",
        }
    )
    row = factory._money("MON-0003", "Other payment", date(2025, 9, 18), 1000)
    data["Work money"].append({**row, "project_ref": "WORK-0002"})
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "no Assembly seat on record" in output
    assert _value(WORKS) == 2
    assert _value("SELECT count(*) FROM money_event") == 3
    linked = (
        "SELECT count(*) FROM work_place wp JOIN work_current w ON w.entity_id = wp.work_id "
        "WHERE w.title->>'en' = 'Test light at the junction'"
    )
    assert _value(linked) == 0
    # The seat and the order number are found later: still the same work.
    data["Works"][1].update(assembly_seat="77 Testac", order_reference="TST-9/2025")
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert _value(WORKS) == 2
    assert _value(linked) == 1
    assert _value("SELECT count(*) FROM money_event") == 3


@pytest.mark.db
@pytest.mark.django_db
def test_a_portal_completion_entry_is_a_report_not_a_certificate(tmp_path: Path) -> None:
    data = factory.rows()
    row = factory._money("MON-0003", "", date(2026, 1, 5), 0)
    data["Work money"].append(
        {**row, "event_type": None, "amount": None, "amount_basis": None}
        | {"stage_in_record": "Completed"}
    )
    unknown = factory._money("MON-0004", "", date(2026, 1, 6), 10)
    data["Work money"].append({**unknown, "event_type": None})  # says nothing: still skipped
    _load(factory.write(tmp_path / "c.xlsx", data))
    kinds = _rows(
        "SELECT c.value #>> '{}' FROM claim c JOIN money_event m ON m.id = c.entity_id "
        "WHERE c.field_key = 'event_type_code' ORDER BY 1"
    )
    assert ("completion_report",) in kinds
    assert len(kinds) == 3


@pytest.mark.db
@pytest.mark.django_db
def test_a_case_without_a_readable_number_loads_and_gets_it_later(tmp_path: Path) -> None:
    data = factory.rows()
    data["Criminal cases"] = [
        {
            "row_ref": f"CASE-000{n}",
            "declaration_ref": "AFF-0001",
            "declared_status": "Pending",
            "source_ref": "SRC-0004",
        }
        for n in (1, 2)
    ]
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "no readable case number" in output
    cases = "SELECT count(*) FROM affidavit_case"
    assert _value(cases) == 2
    data["Criminal cases"][0]["case_number"] = "CC 100/2020"
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert _value(cases) == 2


@pytest.mark.db
@pytest.mark.django_db
def test_the_same_case_number_at_two_police_stations_is_two_cases(tmp_path: Path) -> None:
    data = factory.rows()
    places = [
        {"case_number": "FIR 98/2019", "police_station": "Example North"},
        {"case_number": "FIR 98/2019", "police_station": "Example South"},
        {"case_number": "CC 13/2021", "court": "Example Court"},
        {"case_number": "CC 13/2021"},
        {"case_number": "CC 3/2024", "court": "Example Court"},
        {"case_number": "CC 3/2024", "court": "Example Court"},
    ]
    data["Criminal cases"] = [
        {
            "row_ref": f"CASE-000{n}",
            "declaration_ref": "AFF-0001",
            "declared_status": "Pending",
            "source_ref": "SRC-0004",
            **place,
        }
        for n, place in enumerate(places, 1)
    ]
    cases = "SELECT count(*) FROM affidavit_case"
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert _value(cases) == 4
    # The second station's row on its own still finds its own case.
    data["Criminal cases"] = data["Criminal cases"][1:2]
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert _value(cases) == 4
    stations = _rows(
        "SELECT c.value #>> '{}' FROM claim c JOIN affidavit_case a ON a.id = c.entity_id "
        "WHERE c.field_key = 'police_station.en' ORDER BY 1"
    )
    assert stations == [("Example North",), ("Example South",)]


def _case(number: int, case_number: str, **values: str) -> dict[str, Any]:
    return {
        "row_ref": f"CASE-000{number}",
        "declaration_ref": "AFF-0001",
        "case_number": case_number,
        "sections": "143, 147 IPC",
        "declared_status": "Pending",
        "source_ref": "SRC-0004",
        **values,
    }


SHOWN_NUMBERS = (
    "SELECT DISTINCT ON (a.id) c.value #>> '{}' FROM affidavit_case a "
    "JOIN claim c ON c.entity_id = a.id AND c.field_key = 'case_number' "
    "ORDER BY a.id, c.valid_from DESC, c.chain_seq DESC"
)


def _numbers() -> list[str]:
    return sorted(number for (number,) in _rows(SHOWN_NUMBERS))


@pytest.mark.db
@pytest.mark.django_db
def test_a_corrected_case_number_stays_the_same_case(tmp_path: Path) -> None:
    data = factory.rows()
    data["Criminal cases"] = [_case(1, "FIR 765/2017"), _case(2, "FIR 827/2018")]
    _load(factory.write(tmp_path / "c.xlsx", data))
    assert _numbers() == ["FIR 765/2017", "FIR 827/2018"]
    data["Criminal cases"][0]["case_number"] = "CC 765/2017"
    corrected = factory.write(tmp_path / "d.xlsx", data)
    _load(corrected)
    assert _numbers() == ["CC 765/2017", "FIR 827/2018"]
    # The old number stays in the history, and the same file again changes nothing.
    history = "SELECT count(*) FROM claim WHERE field_key = 'case_number'"
    assert _value(history) == 3
    assert "Added to the database: nothing" in _load(corrected)
    # The number and the police station can be corrected again later.
    data["Criminal cases"][0].update(case_number="ST 765/2017", police_station="Example North")
    _load(factory.write(tmp_path / "e.xlsx", data))
    assert _numbers() == ["FIR 827/2018", "ST 765/2017"]


@pytest.mark.db
@pytest.mark.django_db
def test_a_row_that_now_holds_another_case_is_a_new_case(tmp_path: Path) -> None:
    data = factory.rows()
    data["Criminal cases"] = [_case(1, "FIR 1/2017"), _case(2, "FIR 2/2018")]
    _load(factory.write(tmp_path / "c.xlsx", data))
    # Row 1's case moved to row 3: row 1 is another case, not a corrected number.
    data["Criminal cases"] = [_case(1, "FIR 9/2020"), _case(2, "FIR 2/2018")]
    data["Criminal cases"].append(_case(3, "FIR 1/2017"))
    _load(factory.write(tmp_path / "d.xlsx", data))
    assert _numbers() == ["FIR 1/2017", "FIR 2/2018", "FIR 9/2020"]
    # Other sections too: it cannot be told apart from another case, so it is reported.
    data["Criminal cases"][1].update(case_number="CC 7/2021", sections="420 IPC")
    output = _load(factory.write(tmp_path / "e.xlsx", data), "--all")
    assert "withdraw the old one if it is the same case" in output
    assert _numbers() == ["CC 7/2021", "FIR 1/2017", "FIR 2/2018", "FIR 9/2020"]


@pytest.mark.db
@pytest.mark.django_db
def test_a_bracket_is_part_of_a_party_name(tmp_path: Path) -> None:
    data = factory.rows()
    source = data["Parties"][0]["source_ref"]
    data["Parties"] += [
        {"row_ref": "PTY-0002", "name_en": "Test Congress", "short_name": "TKC"},
        {"row_ref": "PTY-0003", "name_en": "Test Congress (Jacob)", "short_name": "TKC(J)"},
        {
            "row_ref": "PTY-0004",
            "name_en": "Test Unity Centre (Communist)",
            "short_name": "TUC",
            "other_spellings": "TUC(C)",
        },
    ]
    for row in data["Parties"]:
        row["source_ref"] = source
    parties = "SELECT count(*) FROM party_current WHERE short_name->>'en' LIKE 'T%%'"
    data["Candidates"][0]["party"] = "TKC(J)"
    data["Candidates"][1]["party"] = "TUC(C)"
    _load(factory.write(tmp_path / "c.xlsx", data))
    chosen = _rows(
        "SELECT p.short_name->>'en' FROM claim c JOIN party_current p "
        "ON p.public_id = c.value #>> '{}' JOIN candidacy cd ON cd.id = c.entity_id ORDER BY 1"
    )
    assert ("TKC(J)",) in chosen
    assert ("TUC",) in chosen
    assert ("TKC",) not in chosen
    assert _value(parties) == 4


@pytest.mark.db
@pytest.mark.django_db
def test_a_source_staff_recorded_as_national_is_reused(tmp_path: Path) -> None:
    """The same document is stored once (rule 2): a sheet that names a source already on
    record under 'in' cites that record instead of stopping the whole upload."""
    data = factory.rows()
    row = data["Sources"][0]
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("staff_console")
        national = ledger.source(
            SourceDef(
                key="staff",
                title=row["title"],
                publisher=row["issued_by"],
                url=row["url"],
                record_type_code="other",
            ),
            "in",
        )
    _load(factory.write(tmp_path / "a.xlsx", data))
    assert _rows(
        "SELECT id, state_code FROM source_record WHERE original_url = %s AND title->>'en' = %s",
        row["url"],
        row["title"],
    ) == [(national.id, "in")]
    assert _value("SELECT count(*) FROM claim WHERE source_record_id = %s", national.id) > 0


@pytest.mark.db
@pytest.mark.django_db
@pytest.mark.parametrize(("first", "second"), [("kl", "in"), ("in", "kl"), ("kl", "tn")])
def test_a_source_is_reused_wherever_it_is_filed(first: str, second: str) -> None:
    """Issue #132: the state of the record that cites a document first is not a reason to
    refuse it to the next one. It is stored once (rule 2) and keeps its place."""
    definition = SourceDef(
        key="staff",
        title="List of parties",
        publisher="Test Election Commission",
        url="https://example.org/eci/parties",
        record_type_code="other",
    )
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("staff_console")
        stored = ledger.source(definition, first)
        # Another request: nothing is remembered from the first one.
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("staff_console")
        again = ledger.source(definition, second)
    assert again == stored
    assert _rows(
        "SELECT id, state_code FROM source_record WHERE original_url = %s", definition.url
    ) == [(stored.id, first)]
