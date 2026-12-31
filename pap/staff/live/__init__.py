"""Import from a connected live spreadsheet: load, preview, approve, confirm (admins only).

- sheets.py   which spreadsheets are connected, and downloading one (Google Sheets, Excel online)
- plan.py     what a checked load would change, record by record (the preview)
- runs.py     each run's files on the server's disk: nothing of a preview is in the database
- jobs.py     the two background jobs: load and check, then the confirmed import
- views.py    the addresses under /staff/v1/live-sheets and /staff/v1/live-imports

Reading, checking and writing the rows is the collection loader's work (pap/ingest/collection/),
the same as for an uploaded file, so a new spreadsheet needs a setting and no new code.
"""
