"""Blank files for importing records of one kind: Excel (.xlsx) or CSV.

Built from the kind's own fields (pap/staff/registry.py), which the import checks against, so a
template can never ask for something else than the import accepts. Rows whose ID starts with "#"
hold the rules and an example; the import does not read them, so they may stay in the file.
"""

from __future__ import annotations

import csv
import io
from typing import Any

import openpyxl  # type: ignore[import-untyped]
from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-untyped]
from openpyxl.utils import get_column_letter, quote_sheetname  # type: ignore[import-untyped]
from openpyxl.worksheet.datavalidation import DataValidation  # type: ignore[import-untyped]

from pap.staff import csvio
from pap.staff import labels as lb
from pap.staff import registry as r

TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
}
_FORMATS = {
    r.TEXT: "Text",
    r.PLAIN: "Text",
    r.DATE: "Date: YYYY-MM-DD or DD-MM-YYYY",
    r.YEAR: "Year, 4 figures",
    r.WHOLE: "Whole number, 0 or more",
    r.PAISE: "Money in paise, in figures (₹1 = 100 paise), never '35 lakh'",
    r.NUMBER: "Number, 0 or more",
    r.BOOL: "yes or no",
    r.URL: "Web address starting with https://",
    r.CODE: "One value from the list",
    r.REF: "Name of a record already on the platform",
}
_EXAMPLES = {
    r.TEXT: "Example text",
    r.PLAIN: "Example text",
    r.DATE: "2026-05-05",
    r.YEAR: "2026",
    r.WHOLE: "12",
    r.PAISE: "3500000",
    r.NUMBER: "12.5",
    r.BOOL: "yes",
    r.URL: "https://example.org/page",
}
_LOCAL = {"ml": "ഉദാഹരണം"}


def _needed(kind: r.Kind, f: r.Field) -> str:
    if f.required or f.required_on_create:
        return "Required"
    return "Optional"


def _format(f: r.Field) -> str:
    text = _FORMATS[f.type]
    if f.type == r.TEXT and f.language and f.language != "en":
        text = "Text in Malayalam script" if f.language == "ml" else f"Text ({f.language})"
    if f.type == r.REF:
        kinds = [r.KINDS[t].label for t in f.targets if t in r.KINDS]
        text = f"Name of a {' or '.join(kinds)} already on the platform"
        if f.literals:
            text += f", or: {', '.join(f.literals)}"
    if f.create_only or f.identity:
        text += ". Fixed once the record is added"
    return text


def _example(f: r.Field) -> str:
    if f.type == r.CODE:
        options = lb.field_options(f)
        return options[0]["label"] if options else ""
    if f.placeholder and not f.placeholder.lower().startswith("choose"):
        return f.placeholder
    if f.type == r.REF:
        return f.literals[0] if f.literals else "Name shown on the platform"
    if f.type == r.TEXT and f.language in _LOCAL:
        return _LOCAL[f.language]
    return _EXAMPLES[f.type]


def _columns(kind: r.Kind) -> list[dict[str, Any]]:
    """Every column in order: heading, whether it is needed, its form, an example, its list."""
    out: list[dict[str, Any]] = [
        {
            "heading": csvio.ID,
            "needed": "Only to change a record",
            "format": "Leave empty to add a record. To change one, copy its ID from an export",
            "example": "",
            "help": "",
            "options": [],
        }
    ]
    for f in kind.fields:
        options = [o["label"] for o in lb.field_options(f)] if f.type == r.CODE else []
        if f.type == r.BOOL:
            options = ["yes", "no"]
        out.append(
            {
                "heading": f.label,
                "needed": _needed(kind, f),
                "format": _format(f),
                "example": _example(f),
                "help": f.help or "",
                "options": options,
            }
        )
        if f.type == r.REF:
            out.append(
                {
                    "heading": csvio._ref_id_header(f),
                    "needed": "Optional",
                    "format": "ID of that record. Needed only when several have the same name",
                    "example": "",
                    "help": "",
                    "options": [],
                }
            )
    return out


def _notes(columns: list[dict[str, Any]]) -> list[list[str]]:
    """The template's own rows, under the headings."""
    rows = []
    for title, key in (("# Needed?", "needed"), ("# Form", "format"), ("# Example", "example")):
        rows.append([title, *(str(c[key]) for c in columns[1:])])
    return rows


def _steps(kind: r.Kind) -> list[str]:
    steps = [
        f"This file adds or changes records of the kind '{kind.label}'.",
        "Do not rename the headings in row 1. The columns may be in any order.",
        "Write one record per row under the example. Rows whose ID starts with # are notes and "
        "are never imported; you may leave them or delete them.",
        "To change a record, export the table first and copy its ID. An empty cell changes "
        "nothing. To add a record, leave the ID empty.",
        "In the console, open this section, choose Import, and pick the file. You give a reason "
        "and the source of the data there.",
        "The console first shows what would change and every problem by row and column. Nothing "
        "is saved until you confirm, and a file with any problem saves nothing.",
        f"A file holds at most {csvio.MAX_IMPORT_ROWS:,} records and 2 MB.",
        "Never enter phone numbers, home addresses, email addresses or PAN. A date of birth is "
        "entered only for an MP or MLA, from their own affidavit or official member profile.",
    ]
    if not kind.can_create:
        steps.insert(1, "Records of this kind cannot be added here, only changed: fill the ID.")
    return steps


def _csv(kind: r.Kind) -> bytes:
    columns = _columns(kind)
    out = io.StringIO()
    out.write(csvio.BOM)
    writer = csv.writer(out)
    writer.writerow([c["heading"] for c in columns])
    notes = _notes(columns)
    for i, c in enumerate(columns[1:], start=1):
        if c["options"]:
            notes[1][i] = "One of: " + ", ".join(c["options"])
    writer.writerows(notes)
    return out.getvalue().encode("utf-8")


def _xlsx(kind: r.Kind) -> bytes:
    columns = _columns(kind)
    book = openpyxl.Workbook()
    data = book.active
    data.title = csvio.DATA_TAB
    head, quiet = PatternFill("solid", fgColor="E8EAF6"), PatternFill("solid", fgColor="F5F5F5")
    wrap = Alignment(wrap_text=True, vertical="top")
    data.append([c["heading"] for c in columns])
    for row in _notes(columns):
        data.append(row)
    for cell in data[1]:
        cell.font, cell.fill, cell.alignment = Font(bold=True), head, wrap
    for line in data.iter_rows(min_row=2, max_row=4):
        for cell in line:
            cell.font, cell.fill, cell.alignment = Font(italic=True, color="616161"), quiet, wrap
    data.freeze_panes = "B2"

    guide = book.create_sheet("Columns")
    guide.append(["Column", "Needed?", "Form", "Example", "Help"])
    lists = book.create_sheet("Accepted values")
    position = 0
    last = csvio.MAX_IMPORT_ROWS + csvio.SPARE_ROWS
    for i, c in enumerate(columns, start=1):
        letter = get_column_letter(i)
        data.column_dimensions[letter].width = 26
        guide.append([c["heading"], c["needed"], c["format"], c["example"], c["help"]])
        if not c["options"]:
            continue
        position += 1
        column = get_column_letter(position)
        for n, value in enumerate([c["heading"], *c["options"]], start=1):
            lists.cell(row=n, column=position, value=value)
        lists.column_dimensions[column].width = 28
        cells = f"${column}$2:${column}${len(c['options']) + 1}"
        pick = DataValidation(
            type="list",
            formula1=f"{quote_sheetname(lists.title)}!{cells}",
            allow_blank=True,
            showErrorMessage=True,
            error="Choose a value from the list.",
        )
        data.add_data_validation(pick)
        pick.add(f"{letter}5:{letter}{last}")
    if not position:
        lists.append(["This kind has no lists of accepted values."])

    steps = book.create_sheet("How to use")
    for n, text in enumerate(_steps(kind), start=1):
        steps.append([n, text])
        steps.cell(row=n, column=2).alignment = wrap
    steps.column_dimensions["B"].width = 110
    for sheet in (guide, lists):
        for cell in sheet[1]:
            cell.font, cell.fill = Font(bold=True), head
        sheet.freeze_panes = "A2"
    for letter, width in zip("ABCDE", (32, 24, 60, 34, 60), strict=True):
        guide.column_dimensions[letter].width = width
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def build(kind: r.Kind, wanted: str) -> bytes:
    return _csv(kind) if wanted == "csv" else _xlsx(kind)
