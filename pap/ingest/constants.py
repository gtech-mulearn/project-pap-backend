"""Constants of the ingestion package (importer, ledger, photos, workbook loader)."""

from pathlib import Path

from pap.shared.constants import (
    LEDGER_SCHEMA_VERSION,
    ROLE_COUNCILLOR,
    ROLE_WARD_MEMBER,
)

# ---------------------------------------------------------------- pilot scope (Kerala)
STATE = "kl"
PC_DELIMITATION = 2008
AC_DELIMITATION = 2008
WARD_DELIMITATION = 2025
COUNCIL_TERM = "2025-2030"
# Years of slack when comparing a candidate's age at two elections (ages are rounded).
AGE_TOLERANCE = 2
PILOT_PC = 12

# ---------------------------------------------------------------- ledger
SCHEMA_VERSION = LEDGER_SCHEMA_VERSION
HASH_VERSION = "pap-claim-hash-v1"
CHAIN_COLUMNS = (
    "id, state_code, entity_id, field_key, value, valid_from, valid_to, source_record_id, "
    "source_locator, source_kind_code, supersedes_claim_id, schema_version, publishable, "
    "chain_seq, prev_hash, hash"
)

# ---------------------------------------------------------------- photos
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

# ---------------------------------------------------------------- workbooks
MAX_WORKBOOK_BYTES = 25 * 1024 * 1024
REFERENCE_DIR = Path(__file__).resolve().parent / "reference"
# Problems printed by the load_workbook and verify_ledger commands before "... and N more".
MAX_LISTED_PROBLEMS = 50

# Sheet names of the research workbooks.
# The sheet of sitting MPs and MLAs was "Sheet1"; the research team now names it "mp and mla".
SITTING_SHEET_NAMES = ("mp and mla", "Sheet1")
SHEET_ELECTIONS = "elections"
SHEET_FIELD_PROFILE = "B1 Profile"
# MPLADS figures of the Lok Sabha MPs, read from the eSAKSHI dashboard (added 12 Dec 2026).
SHEET_MP_FUND = "mp fund"

# ---------------------------------------------------------------- MP fund (MPLADS)
MPLADS_SOURCE_KEY = "esakshi-mplads"
MPLADS_SOURCE_URL = "https://mplads.mospi.gov.in/digigov/dashboard.html"
MPLADS_PUBLISHER = "Ministry of Statistics and Programme Implementation"
MPLADS_SCHEME_CODE = "mplads"
MPLADS_NAME = "Members of Parliament Local Area Development Scheme"
MPLADS_SHORT_NAME = "MPLADS"
# 'mp fund' money columns (whole rupees, paise allowed) -> claim field. The four stage
# fields (allocated, sanctioned, released, spent) are also published on fund_position_current.
MP_FUND_MONEY_COLUMNS = {
    "Allocated limit (₹)": "allocated_paise",
    "Amount consented for calamity (₹)": "calamity_consented_paise",
    "Works recommended (₹)": "works_recommended_paise",
    "Works sanctioned (₹)": "sanctioned_paise",
    "Works completed (₹)": "works_completed_paise",
    "Expenditure on completed and ongoing works (₹)": "spent_paise",
}
MP_FUND_COUNT_COLUMNS = {
    "Works recommended (no.)": "works_recommended_count",
    "Works sanctioned (no.)": "works_sanctioned_count",
    "Works completed (no.)": "works_completed_count",
}
# Text the research team writes when the dashboard lists nothing (not a zero).
MP_FUND_NONE_LISTED = "None listed"
FUND_STAGE_FIELDS = ("allocated_paise", "sanctioned_paise", "released_paise", "spent_paise")
CURRENCY = "INR"
# Field-team sheets whose rows are not loaded yet (loader pending).
PENDING_SHEETS = (
    "B1 Criminal cases",
    "B2 Projects",
    "B2 Project status updates",
    "B3 Fund totals",
    "B3 Loans",
    "B4 Manifestos",
)

# Constituency names (ECI spelling as in the workbook). AC 77-83 lie in PC 12.
ASSEMBLY_SEATS = {
    77: "Kalamassery",
    78: "Paravur",
    79: "Vypeen",
    80: "Kochi",
    81: "Thripunithura",
    82: "Ernakulam",
    83: "Thrikkakara",
    # The other seats with a member in Ernakulam district (added 4 Dec 2026 with the
    # district-wide MP and MLA workbook). Their Lok Sabha seats lie partly in other districts.
    74: "Perumbavoor",
    75: "Angamaly",
    76: "Aluva",
    84: "Kunnathunad",
    85: "Piravom",
    86: "Muvattupuzha",
    87: "Kothamangalam",
}
LOK_SABHA_SEATS = {11: "Chalakudy", 12: "Ernakulam", 13: "Idukki", 14: "Kottayam"}
# Lok Sabha seat that each Assembly seat belongs to (2008 delimitation).
AC_TO_PC = {
    74: 11,
    75: 11,
    76: 11,
    84: 11,
    85: 14,
    86: 13,
    87: 13,
    **dict.fromkeys(range(77, 84), 12),
}

# Workbook post title -> stored role code.
WARD_POSTS = {"Ward Member": ROLE_WARD_MEMBER, "Councillor": ROLE_COUNCILLOR}
BODY_POSTS = {
    "President": "president",
    "Vice President": "vice_president",
    "Chairperson": "chairperson",
    "Vice Chairperson": "vice_chairperson",
    "Mayor": "mayor",
    "Deputy Mayor": "deputy_mayor",
}
# What the sheets write for a candidate or member who stood for no party (compared without
# case). A blank cell is not one of them: it means the party is not on record.
INDEPENDENT_LABELS = {"ind", "independent"}

# The state code national (all-India) records are filed under.
NATIONAL = "in"
