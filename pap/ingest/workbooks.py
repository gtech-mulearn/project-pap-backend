"""Read the research workbooks into plain records, collecting every problem.

Two workbook layouts are understood:
- the officials workbook ("MP and MLA.xlsx"): sheets "mp and mla" (was Sheet1), elections,
  Contest totals, Sources, and "mp fund" (MPLADS figures per MP, optional);
- the field workbook ("PAP Field Data Collection.xlsx"): sheet B1 Profile. The other field
  sheets (B1 Criminal cases, B2, B3, B4) are read for checks only; rows other than the
  printed examples are reported as "not loaded yet".

Nothing here touches the database. `read_workbook` returns a Batch; if `batch.errors` is
not empty the whole file must be rejected.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]

from pap.ingest import text
from pap.ingest.constants import (
    ASSEMBLY_SEATS,
    BODY_POSTS,
    INDEPENDENT_LABELS,
    LOK_SABHA_SEATS,
    MAX_WORKBOOK_BYTES,
    MP_FUND_COUNT_COLUMNS,
    MP_FUND_MONEY_COLUMNS,
    MP_FUND_NONE_LISTED,
    MPLADS_PUBLISHER,
    MPLADS_SOURCE_KEY,
    MPLADS_SOURCE_URL,
    PENDING_SHEETS,
    REFERENCE_DIR,
    SHEET_ELECTIONS,
    SHEET_FIELD_PROFILE,
    SHEET_MP_FUND,
    SITTING_SHEET_NAMES,
    WARD_POSTS,
)
from pap.shared.constants import INDEPENDENT, SOURCE_KIND_OFFICIAL_DOCUMENT

# ---------------------------------------------------------------- reference lists


@dataclass(frozen=True)
class LocalBodyRef:
    name_en: str
    type_code: str
    lgd_code: str
    assembly_seats: tuple[int, ...]


def local_body_reference() -> dict[str, LocalBodyRef]:
    path = REFERENCE_DIR / "kl_ernakulam_local_bodies.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return {
            row["name_en"]: LocalBodyRef(
                row["name_en"],
                row["type_code"],
                row["lgd_code"],
                tuple(int(n) for n in row["assembly_seats"].split(";")),
            )
            for row in csv.DictReader(handle)
        }


@dataclass(frozen=True)
class ElectionRef:
    key: str
    authority: str
    state_code: str  # routing key of the election record (in = national)
    poll_month: str
    kind: str  # ac-general | pc-general
    seat_type: str  # ac | pc
    year: int
    name_en: str
    # Day the result was declared; the valid_from of every result value.
    # Kerala 2026 uses the date printed on the Form 20 sheets (5 May 2026).
    result_on: date
    body_code: str
    term_label: str | None
    # A by-election fills one vacant seat inside a sitting legislature term: bye_seat is that
    # seat, term_year the year key of the legislature term it belongs to (the general
    # election that formed it), so the winner's office links to that term, not a new one.
    bye_seat: int | None = None
    term_year: int | None = None

    @property
    def type_code(self) -> str:
        """Stored election type: ac_general, pc_general or ac_bye (the seat is in the ID)."""
        return "ac_bye" if self.bye_seat else self.kind.replace("-", "_")


ELECTIONS: dict[str, ElectionRef] = {
    e.key: e
    for e in (
        ElectionRef(
            "assembly-2026",
            "eci",
            "kl",
            "2026-04",
            "ac-general",
            "ac",
            2026,
            "Kerala Assembly election 2026",
            date(2026, 5, 5),
            "state_assembly",
            "16th Kerala Legislative Assembly",
        ),
        ElectionRef(
            "assembly-2021",
            "eci",
            "kl",
            "2021-04",
            "ac-general",
            "ac",
            2021,
            "Kerala Assembly election 2021",
            date(2021, 5, 2),
            "state_assembly",
            "15th Kerala Legislative Assembly",
        ),
        ElectionRef(
            "assembly-bye-2022-ac83",
            "eci",
            "kl",
            "2022-05",
            "ac-bye-83",
            "ac",
            2022,
            "Kerala Assembly by-election 2022 (AC 83 Thrikkakara)",
            date(2022, 6, 3),
            "state_assembly",
            "15th Kerala Legislative Assembly",
            bye_seat=83,
            term_year=2021,
        ),
        ElectionRef(
            "lok-sabha-2024",
            "eci",
            "in",
            "2024-04",
            "pc-general",
            "pc",
            2024,
            "Lok Sabha election 2024",
            date(2024, 6, 4),
            "lok_sabha",
            "18th Lok Sabha",
        ),
        ElectionRef(
            "lok-sabha-2019",
            "eci",
            "in",
            "2019-04",
            "pc-general",
            "pc",
            2019,
            "Lok Sabha election 2019",
            date(2019, 5, 23),
            "lok_sabha",
            "17th Lok Sabha",
        ),
    )
}


# ---------------------------------------------------------------- records


@dataclass(frozen=True)
class SourceDef:
    key: str
    title: str
    publisher: str
    url: str
    record_type_code: str
    document_on: date | None = None
    official_reference: str | None = None
    source_kind_code: str = SOURCE_KIND_OFFICIAL_DOCUMENT
    title_ml: str | None = None  # the title in Malayalam, where the form gave one
    page_count: int | None = None
    # False for a "link only" source: we may cite it but not republish what it says.
    publishable: bool = True
    acquired_via_code: str = "link_cited"
    licence_code: str = "not_recorded"
    note: str | None = None


@dataclass(frozen=True)
class Cite:
    source_key: str
    locator: dict[str, Any]


@dataclass
class Candidate:
    election_key: str
    seat_number: int
    name: str
    name_ml: str | None
    party: str | None
    symbol: str | None
    gender: str | None
    age: int | None
    category: str | None
    votes_evm: int | None
    votes_postal: int | None
    votes_total: int
    won: bool
    is_nota: bool
    votes_cite: Cite
    profile_cite: Cite
    row: int


@dataclass
class ContestTotals:
    election_key: str
    seat_number: int
    values: dict[str, int]
    cite: Cite


@dataclass
class SittingMember:
    election_key: str
    seat_type: str
    seat_number: int
    name: str
    name_ml: str | None
    name_in_result: str
    party: str | None
    gender: str | None
    portfolio: str | None
    term_start: date | None
    roster_cite: Cite
    row: int


@dataclass
class WardMember:
    body: LocalBodyRef
    ward_number: int
    post: str
    name: str
    name_ml: str
    party: str | None
    age: int | None
    sec_member_key: str
    cite: Cite
    row: int


@dataclass
class MpFundRow:
    """One MP's MPLADS figures for a Lok Sabha tenure, as the dashboard showed them."""

    election_key: str  # the Lok Sabha election that began the tenure
    seat_number: int
    tenure_key: str  # ls18
    statement_as_of: date
    values: dict[str, int]  # claim field -> paise or count
    cite: Cite
    row: int


@dataclass
class Batch:
    path: Path
    sources: dict[str, SourceDef] = field(default_factory=dict)
    candidates: list[Candidate] = field(default_factory=list)
    contest_totals: list[ContestTotals] = field(default_factory=list)
    sitting: list[SittingMember] = field(default_factory=list)
    ward_members: list[WardMember] = field(default_factory=list)
    mp_fund: list[MpFundRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def error(self, sheet: str, row: int, message: str) -> None:
        self.errors.append(f"{sheet} row {row}: {message}")


# ---------------------------------------------------------------- reading


def read_workbook(path: Path, *, only_mp_fund: bool = False) -> Batch:
    """Read and check a workbook. only_mp_fund reads just the 'mp fund' sheet (checked
    against the sitting MPs on 'mp and mla'); the other sheets are neither checked nor loaded.
    """
    batch = Batch(path=path)
    if path.suffix.lower() != ".xlsx":
        batch.errors.append(f"{path.name}: only .xlsx workbooks are accepted (no macros)")
        return batch
    if path.stat().st_size > MAX_WORKBOOK_BYTES:
        batch.errors.append(f"{path.name}: larger than {MAX_WORKBOOK_BYTES} bytes")
        return batch
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = {ws.title: _rows(ws) for ws in workbook.worksheets}
    finally:
        workbook.close()

    if only_mp_fund:
        _read_mp_fund_only(batch, sheets)
        return batch
    _check_personal_data(batch, sheets)
    if SHEET_ELECTIONS in sheets and _sitting_sheet(sheets):
        _read_officials(batch, sheets)
    elif SHEET_FIELD_PROFILE in sheets:
        _read_field(batch, sheets)
    else:
        batch.errors.append(f"{path.name}: not a known PAP workbook layout")
    return batch


def _sitting_sheet(sheets: dict[str, Any]) -> str | None:
    for title in sheets:
        if title.strip().lower() in {n.lower() for n in SITTING_SHEET_NAMES}:
            return title
    return None


def _rows(ws: Any) -> list[tuple[int, list[Any]]]:
    out: list[tuple[int, list[Any]]] = []
    for number, row in enumerate(ws.iter_rows(values_only=True), start=1):
        cells = [text.clean(c) for c in row]
        if any(c is not None for c in cells):
            out.append((number, cells))
    return out


def _check_personal_data(batch: Batch, sheets: dict[str, list[tuple[int, list[Any]]]]) -> None:
    for sheet, rows in sheets.items():
        for number, cells in rows:
            for value in cells:
                problem = text.personal_data_error(value)
                if problem:
                    batch.error(sheet, number, problem)


def _header(rows: list[tuple[int, list[Any]]]) -> dict[str, int]:
    _, cells = rows[0]
    return {str(c).rstrip(" *"): i for i, c in enumerate(cells) if c is not None}


def _get(cells: list[Any], header: dict[str, int], name: str) -> Any:
    index = header.get(name)
    if index is None or index >= len(cells):
        return None
    return cells[index]


# ---------------------------------------------------------------- officials workbook


_CITE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Form 20,? AC (\d+)"), "form20-2026-ac{0}"),
    (re.compile(r"ECI Detailed Results,?\s*(?:Kerala Assembly )?2026"), "eci-detailed-2026"),
    (re.compile(r"ECI Statistical Report, Kerala Assembly 2021"), "eci-stat-ac-2021"),
    (re.compile(r"ECI Statistical Report,? (?:\d+,? )?.*Lok Sabha 2024"), "eci-stat-pc-2024"),
    (re.compile(r"ECI Statistical Report, Lok Sabha 2019"), "eci-stat-pc-2019"),
    (
        re.compile(r"CEO Kerala, Kerala Assembly by-election (\d{4}) \(AC (\d+) "),
        "ceo-stat-bye-{0}-ac{1}",
    ),
    (re.compile(r"ECI Statistical Report 33.*18th Lok Sabha 2024"), "eci-stat-pc-2024"),
]


def _cites(citation: str | None) -> list[Cite]:
    found: list[Cite] = []
    for part in (citation or "").split(";"):
        part = part.strip()
        for pattern, key in _CITE_PATTERNS:
            match = pattern.search(part)
            if match:
                found.append(Cite(key.format(*match.groups()), text.page_locator(part)))
                break
    return found


def _officials_sources(batch: Batch, rows: list[tuple[int, list[Any]]]) -> None:
    """Sources sheet plus the ECI reports the rows cite but the sheet does not list."""
    header = _header(rows)
    for number, cells in rows[1:]:
        title = _get(cells, header, "Document")
        url = _get(cells, header, "Link")
        publisher = _get(cells, header, "Publisher")
        notes = _get(cells, header, "Notes") or ""
        if not title:
            continue
        if not url or not publisher:
            batch.error("Sources", number, "every source needs a publisher and a link")
            continue
        keys = [c.source_key for c in _cites(title)]
        match = re.search(r"Form 20, AC (\d+)", title)
        if match:
            keys = [f"form20-2026-ac{match.group(1)}"]
        elif "Detailed Results" in title and "2026" in title:
            keys = ["eci-detailed-2026"]
        elif "Statistical Report" in title and "2021" in title:
            keys = ["eci-stat-ac-2021"]
        if not keys:
            batch.error("Sources", number, f"cannot tell which records cite {title!r}")
            continue
        dated = re.search(r"Dated (\d{2}-\d{2}-\d{4})", notes)
        document_on = text.as_date(dated.group(1))[0] if dated else None
        reference = re.search(r"Ref (\d+)", notes)
        batch.sources[keys[0]] = SourceDef(
            keys[0],
            title,
            publisher,
            url,
            "form_20" if keys[0].startswith("form20") else "election_report",
            document_on,
            reference.group(0) if reference else None,
        )
    for key, title, url in (
        (
            "eci-stat-pc-2024",
            "Statistical Report, Lok Sabha 2024 (ST4920)",
            "https://www.eci.gov.in/statistical-reports",
        ),
        (
            "eci-stat-pc-2019",
            "Statistical Report, Lok Sabha 2019 (ST3743)",
            "https://www.eci.gov.in/statistical-reports",
        ),
    ):
        batch.sources.setdefault(
            key, SourceDef(key, title, "Election Commission of India", url, "election_report")
        )


def _section_election(label: str) -> str | None:
    bye = re.match(r"Kerala Assembly by-election (\d{4}).*?AC (\d+)", label)
    if bye:
        return f"assembly-bye-{bye.group(1)}-ac{bye.group(2)}"
    match = re.match(r"(Kerala Assembly|Lok Sabha) election (\d{4})", label)
    if not match:
        return None
    kind = "assembly" if match.group(1) == "Kerala Assembly" else "lok-sabha"
    return f"{kind}-{match.group(2)}"


def _election_key(label: str | None) -> str | None:
    """'Assembly 2026', 'Kerala Assembly 2026', 'Lok Sabha 2024' -> catalogue key."""
    if not label:
        return None
    match = re.search(r"(Assembly|Lok Sabha)\D*(\d{4})", label)
    if not match:
        return None
    key = f"{'assembly' if match.group(1) == 'Assembly' else 'lok-sabha'}-{match.group(2)}"
    return key if key in ELECTIONS else None


def _read_officials(batch: Batch, sheets: dict[str, list[tuple[int, list[Any]]]]) -> None:
    _officials_sources(batch, sheets.get("Sources", []))
    batch.sources["niyamasabha-members"] = SourceDef(
        "niyamasabha-members",
        "Members of the Kerala Legislative Assembly",
        "Kerala Legislative Assembly",
        "https://www.niyamasabha.org/codes/members.htm",
        "official_roster",
    )
    batch.sources["sansad-ls-members"] = SourceDef(
        "sansad-ls-members",
        "Members of Lok Sabha",
        "Lok Sabha Secretariat",
        "https://sansad.in/ls/members",
        "official_roster",
    )
    _read_candidates(batch, sheets["elections"])
    _read_contest_totals(batch, sheets.get("Contest totals", []))
    _read_sitting(batch, sheets[_sitting_sheet(sheets) or "Sheet1"])
    _read_mp_fund(batch, sheets.get(SHEET_MP_FUND, []))
    for key in (
        {c.votes_cite.source_key for c in batch.candidates}
        | {c.profile_cite.source_key for c in batch.candidates}
        | {t.cite.source_key for t in batch.contest_totals}
    ):
        if key not in batch.sources:
            batch.errors.append(f"citation {key!r} has no row in the Sources sheet")


def _read_candidates(batch: Batch, rows: list[tuple[int, list[Any]]]) -> None:
    sheet = "elections"
    header = _header(rows)
    section: str | None = None
    won_per_contest: dict[tuple[str, int], int] = defaultdict(int)
    for number, cells in rows[1:]:
        first = cells[0]
        if first not in ("Assembly", "Assembly by-election", "Lok Sabha"):
            section = _section_election(str(first)) or section
            continue
        key: str | None
        if first == "Assembly by-election":
            bye_seat, _ = text.whole_number(_get(cells, header, "AC no."), minimum=1)
            bye_key = f"assembly-bye-{_get(cells, header, 'Year')}-ac{bye_seat}"
            key = bye_key if bye_key in ELECTIONS else None
        else:
            key = _election_key(f"{first} {_get(cells, header, 'Year')}")
        if key is None or key != section:
            batch.error(sheet, number, "election type and year do not match a known election")
            continue
        election = ELECTIONS[key]
        # Older layout: one "AC / PC no." column. Current layout: separate "AC no." and "PC no.".
        seat_column = "AC no." if election.seat_type == "ac" else "PC no."
        seat_cell = _get(cells, header, seat_column)
        if seat_cell is None:
            seat_cell = _get(cells, header, "AC / PC no.")
        seat, problem = text.whole_number(seat_cell, minimum=1)
        seats = ASSEMBLY_SEATS if election.seat_type == "ac" else LOK_SABHA_SEATS
        if problem or seat not in seats:
            batch.error(sheet, number, f"seat number not in the pilot: {problem or seat}")
            continue
        name = _get(cells, header, "Candidate")
        if not name:
            batch.error(sheet, number, "candidate name is missing")
            continue
        name_ml = _get(cells, header, "Name in Malayalam")
        if problem := text.malayalam_error(name_ml):
            batch.error(sheet, number, problem)
        votes: dict[str, int | None] = {}
        for column, field_name in (
            ("EVM votes", "evm"),
            ("Postal votes", "postal"),
            ("Total votes", "total"),
        ):
            votes[field_name], problem = text.whole_number(_get(cells, header, column))
            if problem:
                batch.error(sheet, number, f"{column}: {problem}")
        if votes["total"] is None:
            batch.error(sheet, number, "Total votes is missing")
            continue
        if (
            votes["evm"] is not None
            and votes["postal"] is not None
            and votes["evm"] + votes["postal"] != votes["total"]
        ):
            batch.error(sheet, number, "EVM votes + postal votes do not add up to total votes")
        cites = _cites(_get(cells, header, "Source"))
        if not cites:
            batch.error(sheet, number, "no source cited (every value needs a document)")
            continue
        profile = next((c for c in cites if c.source_key.startswith("eci-")), cites[0])
        age, problem = text.whole_number(_get(cells, header, "Age"), minimum=18)
        if problem:
            batch.error(sheet, number, f"Age: {problem}")
        result = _get(cells, header, "Result")
        if result not in (None, "Won"):
            batch.error(sheet, number, f"Result must be Won or empty, got {result!r}")
        is_nota = name == "NOTA"
        party = None if is_nota else _party(batch, sheet, number, cells, header)
        if result == "Won":
            won_per_contest[(key, seat)] += 1
        batch.candidates.append(
            Candidate(
                key,
                seat,
                name,
                text.tidy_name(name_ml) if name_ml else None,
                party,
                _get(cells, header, "Symbol"),
                _get(cells, header, "Gender"),
                age,
                _get(cells, header, "Category"),
                votes["evm"],
                votes["postal"],
                votes["total"],
                result == "Won",
                is_nota,
                cites[0],
                profile,
                number,
            )
        )
    contests = {(c.election_key, c.seat_number) for c in batch.candidates}
    for contest in sorted(contests):
        if won_per_contest[contest] != 1:
            batch.errors.append(
                f"elections: {contest[0]} seat {contest[1]} has {won_per_contest[contest]} "
                "winners; exactly one row must say Won"
            )


def _read_contest_totals(batch: Batch, rows: list[tuple[int, list[Any]]]) -> None:
    if not rows:
        return
    sheet = "Contest totals"
    header = _header(rows)
    columns = {
        "Electors": "electors",
        "Valid votes (candidates)": "valid_votes",
        "Rejected votes": "rejected_votes",
        "NOTA votes": "nota_votes",
        "Total votes polled": "total_votes_polled",
        "Tendered votes": "tendered_votes",
    }
    for number, cells in rows[1:]:
        key = _election_key(_get(cells, header, "Election"))
        seat, problem = text.whole_number(_get(cells, header, "AC no."), minimum=1)
        if key is None or problem or seat not in ASSEMBLY_SEATS:
            batch.error(sheet, number, "unknown election or seat")
            continue
        values: dict[str, int] = {}
        for column, field_name in columns.items():
            value, problem = text.whole_number(_get(cells, header, column))
            if problem:
                batch.error(sheet, number, f"{column}: {problem}")
            elif value is not None:
                values[field_name] = value
        citation = _get(cells, header, "Source")
        cites = _cites(citation)
        if not cites:
            batch.error(sheet, number, "no source cited (every value needs a document)")
            continue
        batch.contest_totals.append(ContestTotals(key, seat, values, cites[0]))


def _read_sitting(batch: Batch, rows: list[tuple[int, list[Any]]]) -> None:
    sheet = "mp and mla"
    header = _header(rows)
    for number, cells in rows[1:]:
        office = _get(cells, header, "Office Type")
        if not office:
            continue  # section banner row (district or Lok Sabha heading)
        seat_label = str(_get(cells, header, "Seat no.") or "")
        match = re.fullmatch(r"(AC|PC) (\d+)", seat_label)
        key = _election_key(_get(cells, header, "Election"))
        if not match or key is None:
            batch.error(sheet, number, f"unknown seat or election for {office!r}")
            continue
        name = _get(cells, header, "Person Name") or _get(cells, header, "Represenative Name")
        if not name:
            continue  # section banner row (district or Lok Sabha heading)
        name_ml = _get(cells, header, "Name in Malayalam")
        if problem := text.malayalam_error(name_ml):
            batch.error(sheet, number, problem)
        term_start, problem = text.as_date(_get(cells, header, "Term Start"))
        if problem:
            batch.error(sheet, number, problem)
        url = _get(cells, header, "Source URL") or ""
        source_key = "sansad-ls-members" if "sansad.in" in url else "niyamasabha-members"
        portfolio = _get(cells, header, "Role / Portfolio")
        party = _party(batch, sheet, number, cells, header)
        batch.sitting.append(
            SittingMember(
                key,
                match.group(1).lower(),
                int(match.group(2)),
                text.person_name(str(name)),
                text.tidy_name(name_ml) if name_ml else None,
                str(_get(cells, header, "Name in election result") or name),
                party,
                _get(cells, header, "Gender"),
                portfolio if portfolio and portfolio not in ("MLA",) else None,
                term_start,
                Cite(source_key, {"url": url}),
                number,
            )
        )


def _read_mp_fund_only(batch: Batch, sheets: dict[str, list[tuple[int, list[Any]]]]) -> None:
    sitting_sheet = _sitting_sheet(sheets)
    if sitting_sheet is None or SHEET_MP_FUND not in sheets:
        batch.errors.append(f"{batch.path.name}: needs the 'mp and mla' and 'mp fund' sheets")
        return
    _check_personal_data(batch, {k: sheets[k] for k in (sitting_sheet, SHEET_MP_FUND)})
    _read_sitting(batch, sheets[sitting_sheet])
    _read_mp_fund(batch, sheets[SHEET_MP_FUND])
    # The sitting members were read only to check the MP names; they are not loaded.
    batch.sitting = []
    if not batch.mp_fund and not batch.errors:
        batch.errors.append(f"{SHEET_MP_FUND}: no rows to load")


_ESAKSHI_CITE = re.compile(r"MPLADS eSAKSHI dashboard,\s*'(.+)' report,\s*Sr\.\s*No\.\s*(\d+)")
_TENURE = re.compile(r"(\d+)(?:st|nd|rd|th) Lok Sabha")


def _read_mp_fund(batch: Batch, rows: list[tuple[int, list[Any]]]) -> None:
    """The 'mp fund' sheet: one row per Lok Sabha MP, figures from the eSAKSHI dashboard.

    Two banner rows sit above the header; a total row and notes sit below the data. The
    ₹ crore columns and the total are spreadsheet formulas (derived), so they are not read.
    """
    sheet = SHEET_MP_FUND
    start = next(
        (i for i, (_, cells) in enumerate(rows) if cells[0] == "Lok Sabha constituency"), None
    )
    if start is None:
        if rows:
            batch.errors.append(f"{sheet}: no header row starting 'Lok Sabha constituency'")
        return
    header = _header(rows[start:])
    sitting = {(m.election_key, m.seat_number): m for m in batch.sitting if m.seat_type == "pc"}
    seen: dict[int, int] = {}
    for number, cells in rows[start + 1 :]:
        label = str(cells[0] or "")
        seat_match = re.match(r"PC (\d+)\b", label)
        figures = [_get(cells, header, c) for c in (*MP_FUND_MONEY_COLUMNS, *MP_FUND_COUNT_COLUMNS)]
        if seat_match is None:
            if label.startswith("Total") or not any(v is not None for v in figures):
                continue  # derived total, notes or blank row
            batch.error(
                sheet, number, f"figures without a Lok Sabha seat ('PC <n> - Name'): {label!r}"
            )
            continue
        seat = int(seat_match.group(1))
        if seat not in LOK_SABHA_SEATS:
            batch.error(sheet, number, f"Lok Sabha seat not in the pilot: {seat}")
            continue
        if seat in seen:
            batch.error(sheet, number, f"PC {seat} is also on row {seen[seat]}")
            continue
        seen[seat] = number

        tenure = _TENURE.fullmatch(str(_get(cells, header, "Tenure") or ""))
        election = next(
            (
                e
                for e in ELECTIONS.values()
                if e.seat_type == "pc" and e.term_label == (tenure.group(0) if tenure else None)
            ),
            None,
        )
        if tenure is None or election is None:
            batch.error(sheet, number, "Tenure must name a known Lok Sabha, e.g. '18th Lok Sabha'")
            continue
        starts, problem_start = text.as_date(_get(cells, header, "Tenure start"))
        ends, problem_end = text.as_date(_get(cells, header, "Tenure end"))
        for problem in (problem_start, problem_end):
            if problem:
                batch.error(sheet, number, problem)
        if starts and ends and ends < starts:
            batch.error(sheet, number, "Tenure end is before Tenure start")
        as_of, problem = text.as_date(_get(cells, header, "Data as on"))
        if problem or as_of is None:
            batch.error(sheet, number, f"Data as on: {problem or 'missing'}")
            continue
        if starts and as_of < starts:
            batch.error(sheet, number, "Data as on is before the tenure started")

        member = sitting.get((election.key, seat))
        name = _get(cells, header, "MP name")
        if member is None:
            batch.error(sheet, number, f"no sitting MP for PC {seat} on the 'mp and mla' sheet")
            continue
        if not name or text.normalise_key(text.person_name(str(name))) != text.normalise_key(
            member.name
        ):
            batch.error(
                sheet,
                number,
                f"MP name {name!r} is not the sitting MP of PC {seat} ({member.name})",
            )
            continue
        if problem := text.malayalam_error(_get(cells, header, "Name in Malayalam")):
            batch.error(sheet, number, problem)
        portal = _get(cells, header, "Name on MPLADS portal")
        if portal and text.normalise_key(text.person_name(str(portal))) != text.normalise_key(
            member.name
        ):
            batch.notes.append(
                f"{sheet} row {number}: portal name {portal!r} differs from {member.name!r} "
                "(kept as the same MP: the row is matched by seat)"
            )

        values: dict[str, int] = {}
        for column, field_name in MP_FUND_MONEY_COLUMNS.items():
            raw = _get(cells, header, column)
            if raw == MP_FUND_NONE_LISTED:
                continue  # the dashboard lists nothing: no value, not zero
            amount, problem = text.paise(raw)
            if problem:
                batch.error(sheet, number, f"{column}: {problem}")
            elif amount is not None:
                values[field_name] = amount
        for column, field_name in MP_FUND_COUNT_COLUMNS.items():
            raw = _get(cells, header, column)
            if raw == MP_FUND_NONE_LISTED:
                continue  # the dashboard lists nothing: no value, not zero
            count, problem = text.whole_number(raw)
            if problem:
                batch.error(sheet, number, f"{column}: {problem}")
            elif count is not None:
                values[field_name] = count
        if not values:
            batch.error(sheet, number, "no figures on the row")
            continue

        citation = str(_get(cells, header, "Source") or "")
        cite = _ESAKSHI_CITE.search(citation)
        if cite is None:
            batch.error(
                sheet,
                number,
                'Source must cite the eSAKSHI report and row, e.g. "MPLADS eSAKSHI dashboard, '
                "'Allocated Limit for Hon'ble MPs' report, Sr. No. 442\" (no source, no publish)",
            )
            continue
        batch.sources.setdefault(
            MPLADS_SOURCE_KEY,
            SourceDef(
                MPLADS_SOURCE_KEY,
                "MPLADS eSAKSHI public dashboard",
                MPLADS_PUBLISHER,
                MPLADS_SOURCE_URL,
                "official_dashboard",
            ),
        )
        batch.mp_fund.append(
            MpFundRow(
                election.key,
                seat,
                f"ls{tenure.group(1)}",
                as_of,
                values,
                Cite(
                    MPLADS_SOURCE_KEY,
                    {
                        "report": cite.group(1),
                        "serial_number": int(cite.group(2)),
                        "citation": citation,
                    },
                ),
                number,
            )
        )


# ---------------------------------------------------------------- field workbook


def _party(
    batch: Batch, sheet: str, number: int, cells: list[Any], header: dict[str, int]
) -> str | None:
    """The party abbreviation, INDEPENDENT when the sheet says so, or None for a blank cell
    (not on record, which is not the same as independent)."""
    label = _get(cells, header, "Party")
    if label is None:
        batch.notes.append(f"{sheet} row {number}: party is blank, kept as not on record")
        return None
    return INDEPENDENT if str(label).lower() in INDEPENDENT_LABELS else str(label)


def _example(cells: list[Any]) -> bool:
    return isinstance(cells[0], str) and cells[0].startswith("Example")


def _read_field(batch: Batch, sheets: dict[str, list[tuple[int, list[Any]]]]) -> None:
    bodies = local_body_reference()
    rows = sheets[SHEET_FIELD_PROFILE]
    header = _header(rows)
    sheet = SHEET_FIELD_PROFILE
    seen_wards: dict[tuple[str, int], int] = {}
    for number, cells in rows[2:]:  # row 2 is the column help text
        if _example(cells):
            continue
        name = _get(cells, header, "Name in English")
        name_ml = _get(cells, header, "Name in Malayalam")
        body_name = _get(cells, header, "Local body")
        post = _get(cells, header, "Post")
        if not (name and name_ml and body_name and post):
            batch.error(sheet, number, "name (both languages), local body and post are required")
            continue
        if problem := text.malayalam_error(name_ml):
            batch.error(sheet, number, problem)
        body = bodies.get(body_name)
        if body is None:
            batch.error(sheet, number, f"unknown local body {body_name!r}")
            continue
        ward_number, problem = text.whole_number(_get(cells, header, "Ward number"), minimum=1)
        if problem or ward_number is None:
            batch.error(sheet, number, f"Ward number: {problem or 'missing'}")
            continue
        if post not in WARD_POSTS and post not in BODY_POSTS and "Standing Committee" not in post:
            batch.error(sheet, number, f"unknown post {post!r}")
            continue
        age, problem = text.whole_number(_get(cells, header, "Age"), minimum=18)
        if problem:
            batch.error(sheet, number, f"Age: {problem}")
        for column in (
            "Total assets: self (₹)",
            "Total assets: spouse and dependants (₹)",
            "Loans and dues (₹)",
            "Number of criminal cases",
        ):
            _, problem = text.whole_number(_get(cells, header, column))
            if problem:
                batch.error(sheet, number, f"{column}: {problem}")
        document = _get(cells, header, "Document (file name)")
        match = re.fullmatch(
            r"https://www\.sec\.kerala\.gov\.in/public/wyr/view/(\d+)", str(document or "")
        )
        if not match:
            batch.error(
                sheet, number, "Document must be the SEC member page link (no source, no publish)"
            )
            continue
        if (body_name, ward_number) in seen_wards:
            batch.error(
                sheet,
                number,
                f"ward {ward_number} of {body_name} is also on row "
                f"{seen_wards[(body_name, ward_number)]}",
            )
            continue
        seen_wards[(body_name, ward_number)] = number
        key = f"sec-wyr-{match.group(1)}"
        batch.sources[key] = SourceDef(
            key,
            f"Elected member record {match.group(1)}, {body_name}",
            "State Election Commission, Kerala",
            str(document),
            "sec_member_record",
        )
        party = _party(batch, sheet, number, cells, header)
        batch.ward_members.append(
            WardMember(
                body,
                ward_number,
                post,
                text.person_name(str(name)),
                text.tidy_name(str(name_ml)),
                party,
                age,
                match.group(1),
                Cite(key, {"url": document}),
                number,
            )
        )
    for other in PENDING_SHEETS:
        real = [n for n, cells in sheets.get(other, [])[2:] if not _example(cells)]
        real = [n for n in real if n > 3]
        if real:
            batch.notes.append(f"{other}: {len(real)} row(s) not loaded yet (loader pending)")
