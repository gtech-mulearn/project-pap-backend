# Code standards

## The ten rules, as code rules
| Rule | In code |
|---|---|
| 1 No fact without a document | A claim cannot be inserted without a `source_record` id (NOT NULL FK). No publish path skips it. |
| 2 Store each document once | Files are keyed by SHA-256; `pap-src:sha256:<hash>`. Same hash = same record. |
| 3 One record per real thing | Identity tables hold only IDs; descriptive values are claims. Only the importer mints IDs. |
| 4 Borrow official identifiers | ECI/LGD/SEC/Wikidata IDs live in `crosswalk` as join keys, never as our primary keys. |
| 5 Store raw values, derive the rest | No stored totals, shares or counts. They are computed when asked, in Python over the ORM (`pap/api/<topic>/helpers.py`). |
| 6 Status is computed | No writable status column, form field or API. Status comes from the pure functions in `pap/api/works/helpers.py` and `pap/api/promises/helpers.py` only. |
| 7 Time is part of every fact | `valid_from`/`valid_to` + `recorded_at`. No UPDATE/DELETE on claims (trigger-enforced); supersede instead. |
| 8 Many languages, one record | Text is a `{bcp47: text}` JSON map (`en`, `ml` required in Kerala), never a second row. |
| 9 Same template for every party | No party-specific branches, scores, rankings or adjectives. Lists sort alphabetically. |
| 10 Open in, open out | The website uses only the public API. `publishable: false` rows never reach exports. |

## Python
- Python 3.12, fully typed (`mypy --strict`), formatted and linted by ruff (line length 100).
- App layout: `pap/db/` holds the ORM models (managed = False, one file per topic). Each API topic is a folder `pap/api/<topic>/` with `urls.py`, `views.py` (DRF class-based generic views + mixins), `serializers.py`, `helpers.py` (ORM reads, status and total rules) and `tests/`. Shared mixins, paging and facts are in `pap/api/common/`. Constants: each module keeps its own in a `constants.py` next to its code (for example `pap/api/works/constants.py`, `pap/ingest/constants.py`). A constant used by two or more modules goes in `pap/shared/constants.py` (languages, versions, place types, role codes, source kinds, public ID prefixes). Never define the same value in two files, and never import another module's `constants.py` for a value that is really shared. Writes go through services (`tasks.py`, importer), never straight from a view. See `pap/api/README.md`.
- No migrations folders and no SQL inside apps: all SQL lives in `database/`.
- Parameterised SQL only. Never build SQL from user input; use `psycopg.sql.Identifier` for names.
- Settings and secrets come from env vars via `config/settings/base.py:env()`. Never hard-code secrets.
- Logs are structured (structlog, JSON). Never log personal data (phone, email, address, DOB, PAN, voter-roll entries, beneficiary names).
- Every flow (ingest, review, publish, read) must be safe to re-run: tasks are idempotent, and `acks_late` is on.

## Data safety
- Government files are untrusted input: type-check, size-limit, malware-scan, and parse without network access. Workbooks are `.xlsx` only, no macros.
- Adapters never touch the DB and never mint IDs; they produce envelopes for the importer.
- The AI model API receives only public document text, never contributor or reporter data, and its output is always a draft.

## Tests
- pytest + pytest-django against a PostgreSQL DB built from `database/` (never Django-created).
- Fixtures are synthetic. Rules code needs planted-error fixtures: wrong list value, "35 lakh", phone number, missing source, end before start, Latin text in a Malayalam field.
- Mark tests needing the database with `@pytest.mark.django_db`.
