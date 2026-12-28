"""Constants of the changes feed."""

SINCE_LENGTH = len("YYYY-MM-DD")

OLDEST = "oldest"
NEWEST = "newest"

# Entity type of a person: their merged IDs are read together.
PERSON = "person"

# Every kind of record, loaded yet or not: the types the database checks on its identity
# tables (tests/test_api.py compares the two). A new identity table adds its kind here.
RECORD_KINDS = frozenset(
    {
        "affidavit",
        "affidavit_asset",
        "affidavit_case",
        "affidavit_education",
        "affidavit_liability",
        "boundary",
        "candidacy",
        "constituency",
        "contest",
        "council_decision",
        "council_meeting",
        "district",
        "election",
        "entity_image",
        "evidence_link",
        "field_observation",
        "front",
        "front_membership",
        "fund_position",
        "fund_scheme",
        "government_claim",
        "legislature_term",
        "loan",
        "local_body",
        "local_body_district",
        "manifesto",
        "money_event",
        "office_term",
        "organisation",
        "party",
        "party_position",
        "party_role",
        "person",
        "person_link",
        "pin_code_ward",
        "place_overlap",
        "post",
        "promise",
        "promise_place",
        "source_record",
        "state",
        "ward",
        "work",
        "work_place",
    }
)
