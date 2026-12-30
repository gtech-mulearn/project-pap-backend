"""Constants shared across the project.

A constant used by one module lives in that module's own `constants.py`. When a second
module needs it, move it here. Values are part of the public contract: change them only
with an ADR (IDs) or an API version bump (vocabularies).
"""

# ---------------------------------------------------------------- languages (rule 8)
# BCP 47 tags of the two required languages. Others (hi, ta) come with later state packs.
LANGUAGES = ("en", "ml")
DEFAULT_LANGUAGE = "en"

# ---------------------------------------------------------------- versions
API_SCHEMA_VERSION = "1.0.0"
LEDGER_SCHEMA_VERSION = "1.0.0"

# ---------------------------------------------------------------- place types
PLACE_LOK_SABHA = "lok_sabha_constituency"
PLACE_ASSEMBLY = "assembly_constituency"
PLACE_LOCAL_BODY = "local_body"
PLACE_WARD = "ward"
PLACE_STATE = "state"
# A district holds local bodies (a dated relation); it is not one of the seat-and-body types.
PLACE_DISTRICT = "district"
PLACE_TYPES = (PLACE_LOK_SABHA, PLACE_ASSEMBLY, PLACE_LOCAL_BODY, PLACE_WARD)

# Election types in the API filters; the local body type shares the place type's spelling.
ELECTION_ASSEMBLY = "assembly"
ELECTION_LOK_SABHA = "lok_sabha"

# ---------------------------------------------------------------- posts and levels
ROLE_MP = "mp"
ROLE_MLA = "mla"
ROLE_WARD_MEMBER = "ward_member"
ROLE_COUNCILLOR = "councillor"
LEVEL_MP = ROLE_MP
LEVEL_MLA = ROLE_MLA
LEVEL_LOCAL_BODY_HEAD = "local_body_head"
LEVEL_WARD_MEMBER = ROLE_WARD_MEMBER
# Roles that mean "a member of a ward" (a municipality calls them councillors).
WARD_ROLES = (ROLE_WARD_MEMBER, ROLE_COUNCILLOR)

# ---------------------------------------------------------------- candidates and parties
INDEPENDENT = "independent"

# ---------------------------------------------------------------- source kinds
SOURCE_KIND_OFFICIAL_DOCUMENT = "official_document"
SOURCE_KIND_COMMUNITY_DATA = "community_data"

# ---------------------------------------------------------------- public ID prefixes
# IDs are permanent (see pap/ingest/ids.py): never change these values.
PREFIX_COUNTRY = "ocd-division/country:in"
PREFIX_PERSON = "pap-person:"
PREFIX_PARTY = "pap-party:"
PREFIX_ELECTION = "pap-election:"
PREFIX_CONTEST = "pap-contest:"
PREFIX_CANDIDACY = "pap-candidacy:"
PREFIX_POST = "pap-post:"
PREFIX_TERM = "pap-term:"
PREFIX_LEGISLATURE = "pap-legislature:"
PREFIX_OVERLAP = "pap-overlap:"
PREFIX_SOURCE_HASH = "pap-src:sha256:"
PREFIX_SOURCE_LINK = "pap-src:link:"
PREFIX_IMAGE = "pap-image:"
PREFIX_SCHEME = "pap-scheme:"
PREFIX_FUND_POSITION = "pap-fundposition:"
# Collection template records (added 14 Dec 2026; permanent once data is published).
PREFIX_FRONT = "pap-front:"
PREFIX_ORGANISATION = "pap-org:"
PREFIX_DISTRICT_LINK = "pap-bodydistrict:"
PREFIX_PERSON_LINK = "pap-personlink:"
PREFIX_AFFIDAVIT = "pap-affidavit:"
PREFIX_WORK = "pap-work:"
PREFIX_WORK_PLACE = "pap-workplace:"
PREFIX_MONEY_EVENT = "pap-moneyevent:"
PREFIX_OBSERVATION = "pap-observation:"
PREFIX_LOAN = "pap-loan:"
PREFIX_MANIFESTO = "pap-manifesto:"
PREFIX_PROMISE = "pap-promise:"
PREFIX_PROMISE_PLACE = "pap-promiseplace:"
PREFIX_EVIDENCE = "pap-evidence:"
PREFIX_GOVERNMENT_CLAIM = "pap-govclaim:"
PREFIX_FRONT_MEMBERSHIP = "pap-frontmember:"
# Added 17 Dec 2026 for records the staff console adds (no loader mints them yet).
PREFIX_PIN_WARD = "pap-pinward:"
PREFIX_PARTY_POSITION = "pap-partyposition:"
PREFIX_PARTY_ROLE = "pap-partyrole:"  # 20 Dec 2026, alter 0021
PREFIX_COUNCIL_MEETING = "pap-councilmeeting:"
PREFIX_COUNCIL_DECISION = "pap-councildecision:"
PREFIX_BOUNDARY = "pap-boundary:"

# ---------------------------------------------------------------- verification
# claim_event type of a checker's one-click verification (at most one per claim, alter 0013).
# Written by the review console and by the collection loader for rows ticked in the sheet.
VERIFIED_EVENT = "verified"
# The role whose holders may verify (bootstrap.sql).
CHECKER_ROLE = "checker"

# ---------------------------------------------------------------- soft delete
# Claim field that withdraws a record (true) or restores it (false). Written only by the
# staff edit API with a reason; the record's other claims stay in the ledger.
WITHDRAWN = "withdrawn"
# Claim field of a work: the official record names no place for it.
PLACE_NOT_STATED = "place_not_stated"
# Posts several people hold at once: a standing committee's members share one post (each
# member's term is keyed by the holder). Every other post has one holder at a time.
SHARED_POSTS = frozenset({"standing_committee_member"})

# ---------------------------------------------------------------- staff roles
# Application roles of signed-in staff (roles.code, seeded by database/seeds/bootstrap.sql).
# Admin may do everything; the others are listed in pap/staff/permissions.py.
STAFF_ADMIN = "admin"
STAFF_EDITOR = "editor"
STAFF_CHECKER = CHECKER_ROLE
STAFF_EXTRACTOR = "extractor"
STAFF_ROLES = (STAFF_ADMIN, STAFF_EDITOR, STAFF_CHECKER, STAFF_EXTRACTOR)
# The state code of national records (parties, fronts): any state's role holder may act on them.
NATIONAL_STATE = "in"
