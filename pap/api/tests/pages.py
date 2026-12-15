"""A filled v2 collection workbook for the page endpoint tests (fake names and links only).

It extends the loader's own test workbook (pap/ingest/tests/collection_factory.py) with the
tabs the pages read: affidavit lines, evidence links, government statements, field
observations, committee roles, promise places, coverage and alliances. Loading it through
`load_collection` means every page is tested on exactly what the real loader writes.
"""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.utils import timezone

from pap.ingest.ledger import Ledger
from pap.ingest.tests import collection_factory as factory

AC77 = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"
PC12 = "ocd-division/country:in/state:kl/delimitation:2008/pc:12"
BODY = "ocd-division/country:in/state:kl/mty:999001"
WARD3 = f"{BODY}/delimitation:2025/ward:3"
ELECTION = "pap-election:eci/kl/2031-04/ac-general"


def rows() -> factory.Rows:
    data = factory.rows()
    data["Sources"] += [
        factory._src(
            "SRC-0006", "progress", "Progress report, quarter to Jun 2031", "portal_report"
        ),
        factory._src("SRC-0007", "statement", "Government progress statement", "press_release"),
        factory._src("SRC-0008", "visit", "Field visit notes", "other"),
    ]
    data["Representatives"] += [
        {
            **factory._rep("REP-0003", "Councillor", None, date(2025, 12, 21), "General election"),
            "name_en": "Test Councillor Three",
            "name_local": "ടെസ്റ്റ് മൂന്ന്",
            "place": "Testtown Municipality",
            "ward_number": 3,
            "legislature_term_ref": None,
        },
        {
            **factory._rep("REP-0004", "Chairperson", None, date(2025, 12, 26), None),
            "name_en": "Test Councillor Three",
            "name_local": "ടെസ്റ്റ് മൂന്ന്",
            "place": "Testtown Municipality",
            "legislature_term_ref": None,
        },
    ]
    data["Committee roles"] = [
        {
            "row_ref": "COM-0001",
            "office_holder_ref": "REP-0003",
            "local_body": "Testtown Municipality",
            "committee": "Works",
            "role": "Chairperson",
            "start_on": date(2026, 1, 5),
            "source_ref": "SRC-0002",
        }
    ]
    data["Education"] = [
        {
            "row_ref": "EDU-0001",
            "declaration_ref": "AFF-0001",
            "qualification": "BA Economics",
            "institution": "Test University",
            "year": "1995",
            "source_ref": "SRC-0004",
        }
    ]
    data["Assets"] += [
        {
            "row_ref": "AST-0002",
            "declaration_ref": "AFF-0001",
            "line_key": "7B-iii",
            "asset_kind": "Immovable",
            "asset_type": "Buildings",
            "owner": "Spouse",
            "amount": 2500000,
            "is_subtotal": "No",
            "source_ref": "SRC-0004",
        },
        {
            "row_ref": "AST-0003",
            "declaration_ref": "AFF-0001",
            "line_key": "7A-total",
            "asset_kind": "Movable",
            "asset_type": "Other movable",
            "owner": "Self",
            "amount": 50000,
            "is_subtotal": "Yes",
            "source_ref": "SRC-0004",
        },
    ]
    data["Liabilities"] = [
        {
            "row_ref": "LIA-0001",
            "declaration_ref": "AFF-0001",
            "line_key": "8-i",
            "liability_type": "Bank loans",
            "owner": "Self",
            "amount": 120000,
            "source_ref": "SRC-0004",
        }
    ]
    data["Criminal cases"] = [
        {
            "row_ref": "CASE-0001",
            "declaration_ref": "AFF-0001",
            "case_number": "CC 12/2029",
            "court": "Test Magistrate Court",
            "sections": "IPC 143",
            "declared_status": "Pending",
            "convicted": "No",
            "source_ref": "SRC-0004",
        }
    ]
    data["Case status checks"] = [
        {
            "row_ref": "CHK-0001",
            "case_ref": "CASE-0001",
            "checked_on": date(2031, 6, 1),
            "current_status": "Pending",
            "next_hearing_on": date(2031, 7, 1),
            "source_ref": "SRC-0008",
        }
    ]
    data["Site checks"] = [
        {
            "row_ref": "SITE-0001",
            "project_ref": "WORK-0001",
            "checked_on": date(2026, 2, 1),
            "how_known": "Site visit",
            "stage_seen": "Work started",
            "work_done_pct": 40,
            "observation": "Road base laid on half the length",
            "source_ref": "SRC-0008",
        }
    ]
    data["Ward sabha visits"] = [
        {
            "row_ref": "VIS-0001",
            "local_body": "Testtown Municipality",
            "ward_number": 3,
            "visited_on": date(2026, 1, 20),
            "observation": "Ward sabha held; drinking water discussed",
            "how_known": "Site visit",
            "source_ref": "SRC-0008",
        }
    ]
    data["Promise places"] = [
        {
            "row_ref": "PP-0001",
            "promise_ref": "PROM-0001",
            "place": "77 Testac",
            "source_ref": "SRC-0005",
        }
    ]
    data["Manifestos"][0].update(
        title="Test Party Alpha manifesto 2031", issued_on=date(2031, 3, 1)
    )
    data["Promises"] += [
        {
            "row_ref": "PROM-0002",
            "manifesto_ref": "MANI-0001",
            "sequence_no": 2,
            "text_original": "Clean the river",
            "topic": "Environment",
            "source_ref": "SRC-0005",
            "page": 3,
        }
    ]
    data["Evidence links"] = [
        {
            "row_ref": "EVI-0001",
            "promise_ref": "PROM-0001",
            "project": "WORK-0001",
            "event_type": "Progress report",
            "event_on": date(2031, 6, 30),
            "documented_quantity": 120,
            "source_ref": "SRC-0006",
        }
    ]
    data["Government claims"] = [
        {
            "row_ref": "GOV-0001",
            "issued_by": "Test Housing Department",
            "subject_type": "Promise",
            "subject": "PROM-0001",
            "statement_original": "300 homes handed over",
            "issued_on": date(2031, 7, 15),
            "stated_figure": 300,
            "source_ref": "SRC-0007",
        }
    ]
    data["Coverage"] = [
        {
            "row_ref": "COV-0001",
            "place": "77 Testac",
            "dataset": "Affidavits MLA and MP candidates",
            "state": "Requested by RTI",
            "checked_on": date(2031, 6, 1),
        }
    ]
    data["Alliances"] = [
        {
            "row_ref": "ALL-0001",
            "name_en": "Test Front",
            "name_local": "ടെസ്റ്റ് മുന്നണി",
            "short_name": "TF",
            "source_ref": "SRC-0002",
        }
    ]
    data["Alliance members"] = [
        {
            "row_ref": "ALM-0001",
            "front": "TF",
            "party": "TPA",
            "from_on": date(2030, 1, 1),
            "source_ref": "SRC-0002",
        }
    ]
    return data


DISTRICT = "ocd-division/country:in/state:kl/district:999"


def add_district() -> None:
    """The test district the factory's local body names ('Testdistrict'). No loader writes
    districts yet, so the test adds one the way the importer writes a place."""
    ledger = Ledger(connection.cursor(), connection.connection)
    ledger.act_as("importer")
    entity_id = ledger.entity(DISTRICT, "district", "kl")
    ledger.identity("district", entity_id, {"state_code": "kl", "lgd_code": "999"})
    ledger.upsert_current(
        "place_current",
        entity_id,
        DISTRICT,
        "kl",
        {"place_type_code": "district", "name": {"en": "Testdistrict"}, "slug": "testdistrict"},
        {},
    )


def load(tmp_path: Path, data: factory.Rows | None = None) -> str:
    """Write the workbook and load it; returns the loader's report."""
    path = factory.write(tmp_path / "pages.xlsx", rows() if data is None else data)
    out = io.StringIO()
    call_command("load_collection", str(path), stdout=out)
    return out.getvalue()


# The factory dates its records in 2031, so the pages are read as of a day after them.
READ_ON = date(2032, 1, 1)


def read_after_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make "today" READ_ON for the API (call it after loading, never before)."""
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: READ_ON)


def get(client: Client, path: str, status: int = 200, **params: Any) -> Any:
    response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == status, response.content
    return response.json()
