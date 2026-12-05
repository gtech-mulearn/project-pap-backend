"""Synthetic workbooks in the research layouts. Fake names only (dev uses synthetic data)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]

FORM20 = "Form 20 AC 77 p. 10; ECI Detailed Results 2026 p. 47"


def officials_rows() -> dict[str, list[list[Any]]]:
    return {
        "Sheet1": [
            [
                "Office Type",
                "Person Name",
                "Name in Malayalam",
                "Constituency / Seat",
                "Role / Portfolio",
                "Term Start",
                "Source URL",
                "Seat no.",
                "Name in election result",
                "Party",
                "Symbol",
                "Gender",
                "Age at election",
                "Category",
                "Election",
                "Votes received",
                "Profile source",
            ],
            [
                "Kerala MLA",
                "Shri Test Person One",
                "ടെസ്റ്റ് ഒന്ന്",
                "Kalamassery (77)",
                "MLA",
                datetime(2026, 5, 21),
                "https://www.niyamasabha.org/codes/members.htm",
                "AC 77",
                "Test Person One",
                "AAA",
                "Star",
                "Female",
                50,
                "General",
                "Kerala Assembly 2026",
                600,
                "ECI Detailed Results 2026 p. 47",
            ],
        ],
        "elections": [
            [
                "Election type",
                "Year",
                "AC / PC no.",
                "Constituency / local body",
                "Candidate",
                "Name in Malayalam",
                "Party",
                "Symbol",
                "Gender",
                "Age",
                "Category",
                "EVM votes",
                "Postal votes",
                "Total votes",
                "Result",
                "Education",
                "Occupation",
                "Total assets (₹)",
                "Liabilities (₹)",
                "Pending criminal cases",
                "Source",
            ],
            ["Kerala Assembly election 2026 (16th Kerala Legislative Assembly)"],
            ["77 Kalamassery"],
            [
                "Assembly",
                "2026",
                77,
                "Kalamassery",
                "Test Person One",
                "ടെസ്റ്റ് ഒന്ന്",
                "AAA",
                "Star",
                "Female",
                50,
                "General",
                590,
                10,
                600,
                "Won",
                None,
                None,
                None,
                None,
                None,
                FORM20,
            ],
            [
                "Assembly",
                "2026",
                77,
                "Kalamassery",
                "Test Person Two",
                None,
                "BBB",
                "Moon",
                "Male",
                44,
                "General",
                395,
                5,
                400,
                None,
                None,
                None,
                None,
                None,
                None,
                FORM20,
            ],
            [
                "Assembly",
                "2026",
                77,
                "Kalamassery",
                "Test Person Three",
                None,
                "IND",
                "Kite",
                "Male",
                39,
                "General",
                98,
                2,
                100,
                None,
                None,
                None,
                None,
                None,
                None,
                FORM20,
            ],
            [
                "Assembly",
                "2026",
                77,
                "Kalamassery",
                "NOTA",
                None,
                "NOTA",
                None,
                None,
                None,
                None,
                9,
                1,
                10,
                None,
                None,
                None,
                None,
                None,
                None,
                "Form 20 AC 77 p. 10",
            ],
        ],
        "Contest totals": [
            [
                "Election",
                "AC no.",
                "Constituency",
                "Electors",
                "Valid votes (candidates)",
                "Rejected votes",
                "NOTA votes",
                "Total votes polled",
                "Tendered votes",
                "Turnout",
                "Source",
            ],
            [
                "Assembly 2026",
                77,
                "Kalamassery",
                1500,
                1100,
                5,
                10,
                1115,
                0,
                0.74,
                "Form 20 AC 77, pp. 1 and 10",
            ],
        ],
        "Sources": [
            ["Document", "Publisher", "Covers", "Link", "Used for", "Notes"],
            [
                "Form 20, AC 77 Kalamassery, Assembly 2026",
                "Chief Electoral Officer, Kerala",
                "Votes",
                "https://example.test/form20",
                "Candidates",
                "Dated 05-05-2026",
            ],
            [
                "10 - Detailed Results, Kerala Assembly 2026 (ST3611)",
                "Election Commission of India",
                "Party",
                "https://example.test/eci",
                "Candidates",
            ],
        ],
    }


B1_HEADER = [
    "Name in English *",
    "Name in Malayalam *",
    "Local body *",
    "Ward number *",
    "Post *",
    "Party *",
    "Age",
    "Highest education *",
    "Occupation",
    "Father's, Karanavar's or husband's name",
    "Total assets: self (₹)",
    "Total assets: spouse and dependants (₹)",
    "Loans and dues (₹)",
    "Number of criminal cases *",
    "Document (file name) *",
    "Page",
    "Notes",
]


def member(
    name: str,
    ml: str,
    ward: int,
    post: str = "Councillor",
    party: str = "AAA",
    link: int = 900001,
    **overrides: Any,
) -> list[Any]:
    row: list[Any] = [
        name,
        ml,
        "Kalamassery Municipality",
        ward,
        post,
        party,
        40,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        f"https://www.sec.kerala.gov.in/public/wyr/view/{link}",
        None,
        None,
    ]
    for index, value in overrides.items():
        row[int(index.removeprefix("c"))] = value
    return row


def field_rows() -> dict[str, list[list[Any]]]:
    return {
        "B1 Profile": [
            B1_HEADER,
            ["As written on the declaration"] + [None] * 16,
            [
                "Example Kumar",
                "ഉദാഹരണം കുമാർ",
                "Kalamassery Municipality",
                12,
                "Ward Member",
                "INC",
                47,
                "Graduate",
                "Business",
                "Example Raman",
                4750000,
                400000,
                800000,
                0,
                "3.0",
            ],
            member("Test Member One", "ടെസ്റ്റ് അംഗം ഒന്ന്", 1, post="Chairperson", link=900001),
            member("Test Member Two", "ടെസ്റ്റ് അംഗം രണ്ട്", 2, party="Independent", link=900002),
        ],
    }


def write(path: Path, sheets: dict[str, list[list[Any]]]) -> Path:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    workbook.save(path)
    return path


BYE_TITLE = "CEO Kerala, Kerala Assembly by-election 2022 (AC 83 Thrikkakara), Statistical Report"
BYE_SOURCE = f"{BYE_TITLE}, sec. VIII"


def bye_election_rows() -> dict[str, list[list[Any]]]:
    """A by-election workbook (AC 83, 2022): a winner, a runner-up and NOTA."""
    header = [
        "Election type", "Year", "PC no.", "Lok Sabha constituency", "AC no.",
        "Assembly constituency", "Candidate", "Name in Malayalam", "Party", "Symbol",
        "Gender", "Age", "Category", "EVM votes", "Postal votes", "Total votes", "Result",
        "Education", "Occupation", "Total assets (₹)", "Liabilities (₹)",
        "Pending criminal cases", "Source",
    ]  # fmt: skip

    def row(
        name: str, ml: str | None, party: str, age: int | None, votes: int, won: bool
    ) -> list[Any]:
        return [
            "Assembly by-election", 2022, 12, "Ernakulam", 83, "Thrikkakara", name, ml, party,
            None, None, age, None, votes - 1, 1, votes, "Won" if won else None, None, None,
            None, None, None, BYE_SOURCE,
        ]  # fmt: skip

    return {
        "mp and mla": [["Office Type", "Represenative Name", "Role / Portfolio", "Seat no."]],
        "elections": [
            header,
            ["Kerala Assembly by-election 2022 (AC 83 Thrikkakara): poll 31 May 2022"],
            row("BYE WINNER", "ബൈ വിന്നർ", "AAA", 56, 700, True),
            row("BYE SECOND", None, "BBB", 43, 300, False),
            row("NOTA", None, "NOTA", None, 11, False),
        ],
        "Sources": [
            ["Document", "Publisher", "Covers", "Link", "Used for", "Notes"],
            [
                BYE_TITLE,
                "Chief Electoral Officer, Kerala",
                "Votes per candidate",
                "https://www.ceo.kerala.gov.in",
                "Candidates",
                "",
            ],
        ],
    }
