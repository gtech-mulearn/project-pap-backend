"""What an open data release holds and what its files are called."""

from __future__ import annotations

import re
from typing import Any

from pap.db import models as db

NAME = "political-accountability-platform"
PACKAGE = "datapackage.json"
README = "README.md"
LICENSE = "LICENSE.txt"
ATTRIBUTION = "ATTRIBUTION.md"
CHECKSUMS = "SHA256SUMS.txt"

FOLDER = "releases"  # inside the public media folder
VERSION = re.compile(r"\d{4}-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?")
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

# Licences a release may carry. Which one is the owner's decision (settings.RELEASE_LICENCE).
LICENCES: dict[str, dict[str, str]] = {
    "ODbL-1.0": {
        "title": "Open Data Commons Open Database License 1.0",
        "path": "https://opendatacommons.org/licenses/odbl/1-0/",
    },
    "CC-BY-4.0": {
        "title": "Creative Commons Attribution 4.0",
        "path": "https://creativecommons.org/licenses/by/4.0/",
    },
    "CC0-1.0": {
        "title": "Creative Commons Zero 1.0",
        "path": "https://creativecommons.org/publicdomain/zero/1.0/",
    },
}

# (file name, title, model). Only tables the public login may read.
TABLES: tuple[tuple[str, str, Any], ...] = (
    ("places", "States, districts, seats, local bodies and wards", db.PlaceCurrent),
    ("place_overlaps", "Which Assembly seat a ward or local body lies in", db.PlaceOverlap),
    ("body_districts", "Which district a local body lies in", db.LocalBodyDistrict),
    ("people", "People", db.PersonCurrent),
    ("person_links", "Official and public pages of people", db.PersonLink),
    ("parties", "Parties", db.PartyCurrent),
    ("fronts", "Alliances", db.Front),
    ("front_members", "Which party is in which alliance, and when", db.FrontMembership),
    ("organisations", "Departments, agencies and lenders", db.OrganisationCurrent),
    ("posts", "Offices of a place", db.Post),
    ("house_terms", "Terms of the Houses and councils", db.LegislatureTerm),
    ("office_terms", "Who held which office, and when", db.OfficeTermCurrent),
    ("elections", "Elections", db.ElectionCurrent),
    ("contests", "One seat in one election", db.Contest),
    ("candidates", "Who stood, and the votes", db.Candidacy),
    ("affidavits", "Affidavits, with totals as declared", db.AffidavitCurrent),
    ("affidavit_education", "Education as declared", db.AffidavitEducation),
    ("affidavit_assets", "Assets as declared", db.AffidavitAsset),
    ("affidavit_liabilities", "Liabilities as declared", db.AffidavitLiability),
    ("affidavit_cases", "Criminal cases as declared", db.AffidavitCase),
    ("manifestos", "Manifestos", db.Manifesto),
    ("promises", "Promises", db.PromiseCurrent),
    ("promise_places", "Places a promise names", db.PromisePlace),
    ("evidence_links", "Documents and works linked to a promise", db.EvidenceLink),
    ("government_claims", "What governments say about promises", db.GovernmentClaim),
    ("works", "Public works", db.WorkCurrent),
    ("work_places", "Where a work is", db.WorkPlace),
    ("money_events", "Each step of a work's money", db.MoneyEvent),
    ("fund_schemes", "Funds and schemes", db.FundSchemeCurrent),
    ("fund_positions", "Fund totals as stated", db.FundPositionCurrent),
    ("loans", "Loans of local bodies", db.LoanCurrent),
)
