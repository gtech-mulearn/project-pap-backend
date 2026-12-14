"""Loader for the PAP data collection template (template_id pap.collection, version 2.x).

One workbook for every state: Start here names the state and the local language, every tab
has its column name in row 1, the machine key in row 2, help text in row 3 and data from
row 4. The column guide of the template is frozen in reference/collection_v2.json (built by
`manage.py build_collection_spec`), so an uploaded file cannot change what is accepted.

- spec.py      the frozen template: tabs, columns, kinds, pick lists
- reader.py    read and check a file without touching the database (issues, typed rows)
- resolve.py   find places, elections, parties and people already in the database
- importer.py  write the rows (idempotent: a re-upload adds nothing)
- checks.py    the checks run before and after every upload
"""
