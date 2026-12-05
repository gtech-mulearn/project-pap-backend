"""Fixed vocabularies of the public API."""

# Who holds a post, from the post's role (shown in this order: people alphabetical inside).
LEVEL_ORDER = [
    "chief_minister",
    "minister",
    "mp",
    "mla",
    "local_body_head",
    "local_body_deputy",
    "ward_member",
    "other",
]
# The levels shown in the "who represents" strip and the people directory.
STRIP_LEVELS = ("mp", "mla", "local_body_head", "ward_member")

LEVEL_BY_ROLE = {
    "chief_minister": "chief_minister",
    "minister": "minister",
    "mp": "mp",
    "mla": "mla",
    "president": "local_body_head",
    "chairperson": "local_body_head",
    "mayor": "local_body_head",
    "vice_president": "local_body_deputy",
    "vice_chairperson": "local_body_deputy",
    "deputy_mayor": "local_body_deputy",
    "ward_member": "ward_member",
    "councillor": "ward_member",
}

# Work and promise status. Computed from evidence only, never typed (rule 6).
STATUS_CODES = ("no_record", "in_progress", "stalled", "modified", "completed", "dropped")

SEARCH_KINDS = ("place", "person", "party", "election", "work", "promise", "source")


def level_of(role_code: str | None) -> str:
    return LEVEL_BY_ROLE.get(role_code or "", "other")
