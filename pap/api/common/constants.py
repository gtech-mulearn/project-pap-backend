"""Constants used by more than one API topic, and by the shared API plumbing."""

import re

from pap.shared.constants import (
    ELECTION_ASSEMBLY,
    ELECTION_LOK_SABHA,
    LEVEL_LOCAL_BODY_HEAD,
    LEVEL_MLA,
    LEVEL_MP,
    LEVEL_WARD_MEMBER,
    PLACE_LOCAL_BODY,
    ROLE_COUNCILLOR,
    ROLE_MLA,
    ROLE_MP,
    ROLE_WARD_MEMBER,
)

# ---------------------------------------------------------------- levels and roles
LEVEL_CHIEF_MINISTER = "chief_minister"
LEVEL_MINISTER = "minister"
LEVEL_LOCAL_BODY_DEPUTY = "local_body_deputy"
LEVEL_OTHER = "other"

# Who holds a post, from the post's role (shown in this order: people alphabetical inside).
LEVEL_ORDER = [
    LEVEL_CHIEF_MINISTER,
    LEVEL_MINISTER,
    LEVEL_MP,
    LEVEL_MLA,
    LEVEL_LOCAL_BODY_HEAD,
    LEVEL_LOCAL_BODY_DEPUTY,
    LEVEL_WARD_MEMBER,
    LEVEL_OTHER,
]
# The levels shown in the "who represents" strip and the people directory.
STRIP_LEVELS = (LEVEL_MP, LEVEL_MLA, LEVEL_LOCAL_BODY_HEAD, LEVEL_WARD_MEMBER)

LEVEL_BY_ROLE = {
    LEVEL_CHIEF_MINISTER: LEVEL_CHIEF_MINISTER,
    LEVEL_MINISTER: LEVEL_MINISTER,
    ROLE_MP: LEVEL_MP,
    ROLE_MLA: LEVEL_MLA,
    "president": LEVEL_LOCAL_BODY_HEAD,
    "chairperson": LEVEL_LOCAL_BODY_HEAD,
    "mayor": LEVEL_LOCAL_BODY_HEAD,
    "vice_president": LEVEL_LOCAL_BODY_DEPUTY,
    "vice_chairperson": LEVEL_LOCAL_BODY_DEPUTY,
    "deputy_mayor": LEVEL_LOCAL_BODY_DEPUTY,
    ROLE_WARD_MEMBER: LEVEL_WARD_MEMBER,
    ROLE_COUNCILLOR: LEVEL_WARD_MEMBER,
}
# Sort order of the strip levels in the people directory (MP first).
STRIP_LEVEL_RANK = {level: rank for rank, level in enumerate(STRIP_LEVELS)}

# ---------------------------------------------------------------- status (rule 6)
# Work and promise status. Computed from evidence only, never typed.
STATUS_NO_RECORD = "no_record"
STATUS_IN_PROGRESS = "in_progress"
STATUS_STALLED = "stalled"
STATUS_MODIFIED = "modified"
STATUS_COMPLETED = "completed"
STATUS_DROPPED = "dropped"
STATUS_CODES = (
    STATUS_NO_RECORD,
    STATUS_IN_PROGRESS,
    STATUS_STALLED,
    STATUS_MODIFIED,
    STATUS_COMPLETED,
    STATUS_DROPPED,
)

# ---------------------------------------------------------------- coverage
# Whether the record has data of a kind yet (drives the "not added yet" screens).
COVERAGE_AVAILABLE = "available"
COVERAGE_NOT_ADDED = "not_added_yet"

# ---------------------------------------------------------------- search
# The kinds of record search can return, in the order results are listed.
SEARCH_KINDS = ("place", "person", "promise", "work", "party", "election", "source")

# ---------------------------------------------------------------- paging
DEFAULT_LIMIT = 50
MAX_LIMIT = 100

# ---------------------------------------------------------------- filters
TERM_YEARS = 5
MAX_PLACES = 20
YEAR_RE = re.compile(r"^\d{4}$")
TENURE_RE = re.compile(r"^(\d{4})-(\d{4})$")

# election_type -> LegislatureTerm.body_code (office terms)
BODY_BY_TYPE = {
    ELECTION_ASSEMBLY: "state_assembly",
    ELECTION_LOK_SABHA: "lok_sabha",
    PLACE_LOCAL_BODY: "local_council",
}
# election_type -> prefix of ElectionCurrent.election_type_code, which keeps the ECI kind
# (ac-general -> ac_general, pc-general -> pc_general; a bye-election would be ac_bye...).
# No local body elections are loaded yet; "sec_" is the State Election Commission's.
ELECTION_CODE_PREFIX = {
    ELECTION_ASSEMBLY: "ac_",
    ELECTION_LOK_SABHA: "pc_",
    PLACE_LOCAL_BODY: "sec_",
}
ELECTION_TYPES = tuple(BODY_BY_TYPE)

# ---------------------------------------------------------------- facts (verification)
PLATFORM = "platform"
VERIFIED_EVENT = "verified"


def level_of(role_code: str | None) -> str:
    return LEVEL_BY_ROLE.get(role_code or "", LEVEL_OTHER)
