-- Rollback 0009: drop what 0009_reports_publication_field.sql created (later alters are rolled back first).

ALTER TABLE review_task DROP CONSTRAINT IF EXISTS review_task_report_id_fkey;
DROP INDEX IF EXISTS claim_event_report_id_idx;
ALTER TABLE claim_event DROP CONSTRAINT IF EXISTS claim_event_report_id_fkey;

DROP TABLE IF EXISTS council_decision;
DROP TABLE IF EXISTS council_meeting;
DROP TABLE IF EXISTS field_observation_source;
DROP TABLE IF EXISTS field_observation;
DROP TABLE IF EXISTS data_release_file;
DROP TABLE IF EXISTS data_release;
DROP TABLE IF EXISTS publish_outbox;
DROP TABLE IF EXISTS search_alias;
DROP TABLE IF EXISTS contribution_event;
DROP TABLE IF EXISTS dead_letter;
DROP TABLE IF EXISTS coverage_entry;
DROP TABLE IF EXISTS rti_reply;
DROP TABLE IF EXISTS rti_request;
DROP TABLE IF EXISTS correction_note;
DROP TABLE IF EXISTS report_source;
DROP TABLE IF EXISTS report;
