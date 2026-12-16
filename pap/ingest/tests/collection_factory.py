"""Synthetic workbooks in the collection template layout (v2). Fake names and links only."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]
from openpyxl.workbook.defined_name import DefinedName  # type: ignore[import-untyped]

from pap.ingest.collection.spec import load_spec

Rows = dict[str, list[dict[str, Any]]]

URL = "https://example.org/pap-test"


def rows() -> Rows:
    """One small, consistent filling of most tabs (an Assembly seat, its election, two
    candidates, the winner as MLA and minister, a work with money, a fund total, an
    affidavit, a manifesto with a promise)."""
    election = "Test Assembly 2031"
    seat = "77 Testac"
    return {
        "Sources": [
            _src("SRC-0001", "form20", "Form 20, AC 77 Testac", "form_20"),
            _src("SRC-0002", "members", "Members of the Test Assembly", "member_list"),
            _src("SRC-0003", "sanction", "Sanction order TST-1", "sanction_order"),
            _src("SRC-0004", "affidavit", "Affidavit, Test Candidate One", "affidavit_form_26"),
            _src("SRC-0005", "manifesto", "Test Party Alpha manifesto", "manifesto"),
        ],
        "Parties": [
            {
                "row_ref": "PTY-0001",
                "name_en": "Test Party Alpha",
                "name_local": "ടെസ്റ്റ് പാർട്ടി",
                "short_name": "TPA",
                "recognition": "State party",
                "colour": "#123ABC",
                "source_ref": "SRC-0002",
            }
        ],
        "Fund schemes": [
            {
                "row_ref": "SCH-0001",
                "scheme_code": "test_sdf",
                "name_en": "Test Special Development Fund",
                "name_local": "ടെസ്റ്റ് ഫണ്ട്",
                "fund_group": "MLA fund",
                "gov_level": "State",
                "source_ref": "SRC-0003",
            }
        ],
        "Seats": [
            {
                "row_ref": "SEAT-0002",
                "seat_type": "Assembly seat (MLA)",
                "eci_number": 77,
                "delimitation_year": 2008,
                "name_en": "Testac",
                "name_local": "ടെസ്റ്റ്",
                "reservation": "General",
                "parent_pc": "12 Testpc",
                "source_ref": "SRC-0001",
            },
            {
                "row_ref": "SEAT-0001",
                "seat_type": "Lok Sabha seat (MP)",
                "eci_number": 12,
                "delimitation_year": 2008,
                "name_en": "Testpc",
                "name_local": "ടെസ്റ്റ്പിസി",
                "source_ref": "SRC-0001",
            },
        ],
        "Local bodies": [
            {
                "row_ref": "LB-0001",
                "body_type": "Municipality / municipal council",
                "lgd_code": "999001",
                "name_en": "Testtown Municipality",
                "name_local": "ടെസ്റ്റ് നഗരസഭ",
                "district": "Testdistrict",
                "source_ref": "SRC-0001",
            }
        ],
        "Wards": [
            {
                "row_ref": "WARD-0001",
                "local_body": "Testtown Municipality",
                "delimitation_year": 2025,
                "ward_number": 3,
                "name_en": "Test Ward",
                "name_local": "ടെസ്റ്റ് വാർഡ്",
                "source_ref": "SRC-0001",
            }
        ],
        "Seat and ward overlap": [
            {
                "row_ref": "OVL-0001",
                "local_body": "Testtown Municipality",
                "assembly_seat": seat,
                "overlap_kind": "Whole",
                "source_ref": "SRC-0001",
            }
        ],
        "Elections": [
            {
                "row_ref": "ELEC-0001",
                "election": election,
                "authority": "Election Commission of India",
                "election_type": "Assembly general election",
                "poll_on": date(2031, 4, 9),
                "count_on": date(2031, 5, 4),
                "source_ref": "SRC-0001",
            }
        ],
        "House terms": [
            {
                "row_ref": "TERM-0001",
                "body": "State Assembly",
                "term_label": "20th Test Assembly",
                "election": election,
                "start_on": date(2031, 5, 10),
                "source_ref": "SRC-0002",
            }
        ],
        "Seat results": [
            {
                "row_ref": "RES-0001",
                "election": election,
                "seat": seat,
                "electors": 1000,
                "nota_votes": 10,
                "rejected_votes": 2,
                "stated_total_polled": 610,
                "source_ref": "SRC-0001",
                "page": 3,
            }
        ],
        "Candidates": [
            _candidate("CAND-0001", "Test Candidate One", "ടെസ്റ്റ് ഒന്ന്", "TPA", 300, 5, 305),
            _candidate("CAND-0002", "Test Candidate Two", "ടെസ്റ്റ് രണ്ട്", "Independent", 290, 5, None),
        ],
        "Representatives": [
            _rep("REP-0001", "mla", None, date(2031, 5, 10), "General election"),
            _rep("REP-0002", "Minister", "Minister for Testing", date(2031, 5, 20), None),
        ],
        "Profile links": [
            {
                "row_ref": "LINK-0001",
                "office_holder_ref": "REP-0001",
                "link_type": "Wikipedia",
                "url": f"{URL}/wiki/one",
                "source_ref": "SRC-0002",
            }
        ],
        "Affidavits": [
            {
                "row_ref": "AFF-0001",
                "election": election,
                "seat": seat,
                "name_in_declaration": "Test Candidate One",
                "filed_on": date(2031, 3, 20),
                "age": 51,
                "highest_education": "Graduate",
                "pending_cases_stated": 0,
                "source_ref": "SRC-0004",
            }
        ],
        "Assets": [
            {
                "row_ref": "AST-0001",
                "declaration_ref": "AFF-0001",
                "line_key": "7A-i",
                "asset_kind": "Movable",
                "asset_type": "Cash",
                "owner": "Self",
                "amount": 50000,
                "is_subtotal": "No",
                "source_ref": "SRC-0004",
                "page": 4,
            }
        ],
        "Works": [
            {
                "row_ref": "WORK-0001",
                "title_en": "Test road to the market",
                "fund_scheme": "Test Special Development Fund",
                "sanction_fy": "2025-26",
                "assembly_seat": seat,
                "local_body": "Testtown Municipality",
                "ward_numbers": "3",
                "order_reference": "TST-1/2025",
                "is_multi_seat": "No",
                "source_ref": "SRC-0003",
            }
        ],
        "Work money": [
            _money("MON-0001", "Administrative sanction", date(2025, 6, 1), 5000000),
            _money("MON-0002", "Fund release", date(2025, 8, 1), 2000000),
        ],
        "Fund totals": [
            {
                "row_ref": "FUND-0001",
                "recipient": seat,
                "fund_scheme": "Test Special Development Fund",
                "fy": "2025-26",
                "allocated": 50000000,
                "spent": 1000000,
                "as_of": date(2026, 3, 31),
                "source_ref": "SRC-0003",
            }
        ],
        "Manifestos": [
            {
                "row_ref": "MANI-0001",
                "issuer_type": "Party",
                "issuer": "TPA",
                "election": election,
                "language": "English",
                "page_count": 10,
                "how_obtained": "Online",
                "source_ref": "SRC-0005",
            }
        ],
        "Promises": [
            {
                "row_ref": "PROM-0001",
                "manifesto_ref": "MANI-0001",
                "sequence_no": 1,
                "text_original": "Build 500 homes",
                "topic": "Housing",
                "target_quantity": 500,
                "target_unit": "Homes",
                "source_ref": "SRC-0005",
                "page": 2,
            }
        ],
    }


def _src(key: str, slug: str, title: str, kind: str) -> dict[str, Any]:
    return {
        "row_ref": key,
        "url": f"{URL}/{slug}.pdf",
        "title": title,
        "issued_by": "Test Office",
        "document_on": date(2031, 5, 5),
        "document_type": kind,
        "how_obtained": "Downloaded",
        "link_only": "No",
    }


def _candidate(
    key: str, name: str, name_ml: str, party: str, evm: int, postal: int, total: int | None
) -> dict[str, Any]:
    return {
        "row_ref": key,
        "contest_ref": "RES-0001",
        "ballot_name_en": name,
        "name_local": name_ml,
        "name_local_origin": "Printed in an official document",
        "party": party,
        "gender": "Female",
        "age": 51,
        "votes_evm": evm,
        "votes_postal": postal,
        "stated_votes_total": total,
        "source_ref": "SRC-0001",
        "page": 3,
    }


def _rep(
    key: str, post: str, portfolio: str | None, start: date, kind: str | None
) -> dict[str, Any]:
    return {
        "row_ref": key,
        "name_en": "Test Candidate One",
        "title": "Smt.",
        "name_local": "ടെസ്റ്റ് ഒന്ന്",
        "post": post,
        "place": "77 Testac",
        "party": "TPA",
        "start_on": start,
        "start_kind": kind,
        "portfolio": portfolio,
        "legislature_term_ref": "TERM-0001",
        "gender": "Female",
        "source_ref": "SRC-0002",
    }


def _money(key: str, kind: str, when: date, amount: int) -> dict[str, Any]:
    return {
        "row_ref": key,
        "project_ref": "WORK-0001",
        "event_type": kind,
        "event_on": when,
        "amount": amount,
        "amount_basis": "Amount of this step only",
        "source_ref": "SRC-0003",
    }


def write(
    path: Path,
    data: Rows | None = None,
    *,
    state: str | None = "Kerala",
    language: str | None = "Malayalam",
    template_id: str = "pap.collection",
    version: str = "2.1",
    drop: frozenset[str] = frozenset(),
) -> Path:
    """A workbook in the template layout: Start here, then every tab of the spec, without
    the column keys in `drop` (a file made from an older template)."""
    data = copy.deepcopy(rows() if data is None else data)
    spec = load_spec()
    workbook = openpyxl.Workbook()
    start = workbook.active
    start.title = "Start here"
    start["B1"] = "PAP data collection template"
    start["B5"], start["C5"] = "Your state *", state
    start["B6"], start["C6"] = "Local language for names *", language
    start["B80"], start["C80"] = "template_id", template_id
    start["B81"], start["C81"] = "template_version", version
    workbook.defined_names["SelectedState"] = DefinedName(
        "SelectedState", attr_text="'Start here'!$C$5"
    )
    workbook.defined_names["LocalLanguage"] = DefinedName(
        "LocalLanguage", attr_text="'Start here'!$C$6"
    )
    for tab in spec.tabs.values():
        ws = workbook.create_sheet(tab.name)
        columns = [c for c in tab.columns if c.key not in drop]
        ws.append([c.label + (" *" if c.required else "") for c in columns])
        ws.append([c.key for c in columns])
        ws.append(["help" for _ in columns])
        for record in data.get(tab.name, []):
            ws.append([record.get(c.key) for c in columns])
    workbook.save(path)
    return path
