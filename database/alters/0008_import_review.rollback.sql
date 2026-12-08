-- Rollback 0008: drop what 0008_import_review.sql created (later alters are rolled back first).

ALTER TABLE claim_event DROP CONSTRAINT IF EXISTS claim_event_check_entry_id_fkey;
DROP INDEX IF EXISTS claim_draft_claim_id_idx;
ALTER TABLE claim DROP CONSTRAINT IF EXISTS claim_draft_claim_id_fkey;
ALTER TABLE person_match_input DROP CONSTRAINT IF EXISTS person_match_input_import_row_id_fkey;

DROP TABLE IF EXISTS person_redirect;
DROP TABLE IF EXISTS merge_log;
DROP TABLE IF EXISTS external_id;
DROP TABLE IF EXISTS check_entry;
DROP TABLE IF EXISTS review_task;
DROP TABLE IF EXISTS merge_queue_item;
DROP TABLE IF EXISTS draft_claim;
DROP TABLE IF EXISTS import_row;
DROP TABLE IF EXISTS import_batch_file;
DROP TABLE IF EXISTS import_sheet;
DROP TABLE IF EXISTS import_batch;
DROP TABLE IF EXISTS adapter_run;
