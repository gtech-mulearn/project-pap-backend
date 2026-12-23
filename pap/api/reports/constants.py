"""Constants of the reader messages' shared checks."""

ISSUE_KINDS = {
    "number_wrong": "correction",
    "wrong_person_or_party": "correction",
    "out_of_date": "correction",
    "record_missing": "missing_source",
    "translation": "correction",
    "other": "correction",
}
MAX_DESCRIPTION = 2000
MAX_URL = 500
