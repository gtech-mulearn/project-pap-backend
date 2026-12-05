-- 0015: a derived search key on the public person projection (search fixes, 5 Dec 2026).
--
-- Readers type one name many ways ("V. D. Satheesan", "vd sadishan", "vdsatheesan"). The
-- importer writes search_key from the English name with one fixed folding (initials joined,
-- common spelling variants folded; see pap/util/names.py) and the search API folds the
-- reader's text the same way, then matches by trigram word similarity. The key is derived
-- from the name claim and never typed by hand. Existing rows fill when the workbook is
-- loaded again (the importer rebuilds every person projection). pap_read already has a
-- table-level SELECT on person_current, so no new grant is needed.

ALTER TABLE person_current ADD COLUMN search_key text;
COMMENT ON COLUMN person_current.search_key IS
    'Derived folded form of the English name for search (pap/util/names.py). Written by the importer; never typed.';
CREATE INDEX person_current_search_key_trgm_idx ON person_current USING gin (search_key gin_trgm_ops);
