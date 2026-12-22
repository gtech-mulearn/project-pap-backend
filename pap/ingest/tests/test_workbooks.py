"""Workbook checks: a clean file passes; each planted error rejects the whole file."""

from __future__ import annotations

from pathlib import Path

import pytest

from pap.ingest import text
from pap.ingest.tests import factories
from pap.ingest.workbooks import read_workbook


def test_clean_officials_workbook_passes(tmp_path: Path) -> None:
    batch = read_workbook(factories.write(tmp_path / "o.xlsx", factories.officials_rows()))
    assert batch.errors == []
    assert len(batch.candidates) == 4  # 3 candidates + NOTA
    assert [c.won for c in batch.candidates if not c.is_nota] == [True, False, False]
    assert batch.candidates[2].party == "independent"  # IND in the sheet
    assert batch.sitting[0].name == "Test Person One"  # courtesy title dropped
    assert batch.candidates[0].votes_cite.locator["pages"] == "10"


def test_clean_field_workbook_passes_and_skips_example(tmp_path: Path) -> None:
    batch = read_workbook(factories.write(tmp_path / "f.xlsx", factories.field_rows()))
    assert batch.errors == []
    assert [m.ward_number for m in batch.ward_members] == [1, 2]
    assert batch.ward_members[1].party == "independent"


def _officials_with(change: tuple[str, int, int, object]) -> dict[str, list[list[object]]]:
    sheets = factories.officials_rows()
    sheet, row, column, value = change
    sheets[sheet][row][column] = value
    return sheets


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("elections", 3, 13, "35 lakh"), "whole number"),
        (("elections", 3, 11, 591), "do not add up"),
        (("elections", 4, 20, None), "no source cited"),
        (("elections", 4, 14, "Won"), "2 winners"),
        (("elections", 3, 5, "Test ഒന്ന്"), "Latin letters"),
        (("Sheet1", 1, 4, "Office 9847012345"), "phone number"),
        (("Sheet1", 1, 4, "write to x@example.com"), "email address"),
    ],
)
def test_planted_errors_reject_officials(
    tmp_path: Path, change: tuple[str, int, int, object], message: str
) -> None:
    batch = read_workbook(factories.write(tmp_path / "o.xlsx", _officials_with(change)))
    assert any(message in e for e in batch.errors), batch.errors


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (factories.member("A", "എ", 3, c2="Nowhere Panchayat"), "unknown local body"),
        (factories.member("A", "എ", 0), "Ward number"),
        (factories.member("A", "Latin only", 3), "Latin letters"),
        (factories.member("A", "എ", 3, c14="scan.pdf"), "SEC member page"),
        (factories.member("A", "എ", 2, link=900009), "also on row"),
        (factories.member("A", "എ", 3, c10="35 lakh"), "whole number"),
    ],
)
def test_planted_errors_reject_field(tmp_path: Path, row: list[object], message: str) -> None:
    sheets = factories.field_rows()
    sheets["B1 Profile"].append(row)
    batch = read_workbook(factories.write(tmp_path / "f.xlsx", sheets))
    assert any(message in e for e in batch.errors), batch.errors


def test_only_xlsx(tmp_path: Path) -> None:
    path = tmp_path / "book.xlsm"
    path.write_bytes(b"not a workbook")
    assert "only .xlsx" in read_workbook(path).errors[0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Shri V. D. Satheesan", "V. D. Satheesan"),
        ("Adv. Smt. A B", "A B"),
        ("Adv.v.d.satheesan", "v.d.satheesan"),
        ("Advocate A.m.ariff", "A.m.ariff"),
        ("Adv, Joice George", "Joice George"),
        ("Prof. Leslie Pallath", "Leslie Pallath"),
        ("Prof C Raveendranath", "C Raveendranath"),
        ("Professor K Mathew", "K Mathew"),
        ("Profulla Das", "Profulla Das"),
        ("Advaith", "Advaith"),
        ("Drishya", "Drishya"),
        ("Abc", "Abc"),
    ],
)
def test_person_name_drops_titles(value: str, expected: str) -> None:
    assert text.person_name(value) == expected


def test_personal_data_ignores_links_and_short_numbers() -> None:
    assert text.personal_data_error("https://www.sec.kerala.gov.in/public/wyr/view/101613") is None
    assert text.personal_data_error("Ref 1777955830") is None
    assert text.personal_data_error("+91 98470 12345") is not None
