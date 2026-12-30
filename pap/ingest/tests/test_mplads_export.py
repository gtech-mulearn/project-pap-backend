"""A works report from the MPLADS portal must add up to its own Grand Total (made-up rows)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

HEADER = ["Sr. No.", "Work", "Recommended Date", "Recommended Amount ( ₹ )", "Status"]


def report(folder: Path, rows: list[list[Any]], total: Any, broken_styles: bool = False) -> Path:
    book = openpyxl.Workbook()
    sheet = book.worksheets[0]
    for row in (["Works Recommended"], HEADER, *rows, ["Grand Total", "", "", "", total]):
        sheet.append(row)
    path = folder / "report.xlsx"
    book.save(path)
    if broken_styles:  # the portal's own files carry styles that openpyxl refuses
        with zipfile.ZipFile(path) as source:
            parts = {name: source.read(name) for name in source.namelist()}
        parts["xl/styles.xml"] = parts["xl/styles.xml"].replace(b"patternFill", b"noFill")
        with zipfile.ZipFile(path, "w") as target:
            for name, content in parts.items():
                target.writestr(name, content)
    return path


def said(path: Path) -> str:
    out = io.StringIO()
    call_command("check_mplads_export", str(path), stdout=out)
    return out.getvalue()


ROWS: list[list[Any]] = [["1", "Road", "", "250000", "NA"], ["2", "Lamp", "", "100000.50", "NA"]]


def test_a_complete_report_passes(tmp_path: Path) -> None:
    assert "2 works" in said(report(tmp_path, ROWS, "350000.50"))


def test_the_portals_broken_style_sheet_is_no_problem(tmp_path: Path) -> None:
    path = report(tmp_path, ROWS, "350000.50", broken_styles=True)
    with pytest.raises(Exception):  # noqa: B017 - the kind of error is openpyxl's own business
        openpyxl.load_workbook(path)
    assert "2 works" in said(path)


def test_a_work_with_nothing_paid_yet_is_fine(tmp_path: Path) -> None:
    assert "3 works" in said(report(tmp_path, [*ROWS, ["3", "Well", "", "", ""]], "350000.50"))


@pytest.mark.parametrize(
    ("rows", "total"),
    [
        (ROWS, "900000"),  # cut: the total counts works that are not in the file
        ([ROWS[0], ["3", "Lamp", "", "100000.50", "NA"]], "350000.50"),  # row 2 is missing
        ([*ROWS, ["3", "Well", "", "2 lakh", "NA"]], "350000.50"),
        ([], "0"),
    ],
)
def test_a_report_that_is_not_complete_is_refused(
    tmp_path: Path, rows: list[list[Any]], total: str
) -> None:
    with pytest.raises(CommandError, match="must not be used"):
        said(report(tmp_path, rows, total))


def test_a_file_that_is_not_a_report_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "notes.xlsx"
    path.write_text("not a workbook")
    with pytest.raises(CommandError, match="must not be used"):
        said(path)
