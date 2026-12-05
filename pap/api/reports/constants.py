"""Constants of the public error-report intake."""

# The report table is written through its own database role (report_intake) in production.
# Point this at that database alias when it exists; every write uses it.
REPORT_DB_ALIAS = "default"
INTAKE_SERVICE_KEY = "report_intake"

ISSUE_KINDS = {
    "number_wrong": "correction",
    "wrong_person_or_party": "correction",
    "out_of_date": "correction",
    "record_missing": "missing_source",
    "translation": "correction",
    "other": "correction",
}
FIELDS = (
    "page_path",
    "issue_kind",
    "description",
    "suggested_url",
    "target_id",
    "submission_key",
    "lang",
)
MAX_DESCRIPTION = 2000
MAX_URL = 500
