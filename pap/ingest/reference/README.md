# Reference lists for the workbook loader

Development seed data, not facts for publication. Check every row against the official
source before production; IDs built from these codes are permanent once published.

## kl_ernakulam_local_bodies.csv
The 31 local bodies of the Ernakulam Lok Sabha pilot, as named in the research workbook.

- `lgd_code`: Local Government Directory code. Looked up on 3 Dec 2026 from Wikidata
  (P6425). `official_snippet` rows were also seen on secc.gov.in (Government of India,
  organised by LGD code), but only in search snippets. **Confirm all 31 against the LGD
  download (lgdirectory.gov.in) before production.**
  - North Paravur is `unsure`: a second Wikidata item ("Paravur Municipality") carries 252256.
  - Ernakulam district LGD code: 555 (Kerala 32).
- `assembly_seats`: Assembly segment(s) (2008 delimitation) each body lies in, per the
  Delimitation of Parliamentary and Assembly Constituencies Order, 2008. Kochi Corporation
  is split across AC 80–83; the ward-level split is not loaded yet, so the corporation is
  linked to all four without shares. Check against the Order before production.

## kl_person_merges.json
Reviewed decisions on people the loaders recorded twice, one record for each election. A merge
lives only in the database, so after a database is built again from the collection sheet run
`python manage.py apply_person_merges` (`--check` to preview). It makes only the merges that
are missing and leaves an editor's reversal alone. Add a row here when an editor merges two
candidates in the console.
