-- Rollback 0015: drop the search key and its index from the public person projection.
DROP INDEX IF EXISTS person_current_search_key_trgm_idx;
ALTER TABLE person_current DROP COLUMN search_key;
