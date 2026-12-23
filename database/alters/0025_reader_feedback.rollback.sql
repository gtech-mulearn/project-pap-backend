-- Rollback 0025: no ratings, reader accounts, replies or switches.
-- Drops every reader's details, rating and reply. Refuses while a comment, or a message closed
-- as answered or rejected, exists: the old checks cannot hold them. Decide on those rows first.
GRANT USAGE ON SCHEMA public TO report_intake;
GRANT SELECT (id, public_id) ON entity TO report_intake;
GRANT SELECT (id, service_key) ON "user" TO report_intake;
GRANT SELECT, INSERT ON report TO report_intake;

REVOKE SELECT (id, public_id, entity_type_code) ON entity FROM reader_intake;
REVOKE SELECT (id, service_key) ON "user" FROM reader_intake;
REVOKE SELECT (entity_id, public_id) ON work_current FROM reader_intake;
REVOKE ALL ON report FROM reader_intake;
REVOKE USAGE ON SCHEMA public FROM reader_intake;

DROP TABLE report_reply;
ALTER TABLE report DROP CONSTRAINT report_comment_check;
ALTER TABLE report DROP CONSTRAINT report_sender_role_code_check;
ALTER TABLE report DROP CONSTRAINT report_resolution_code_check;
ALTER TABLE report ADD CONSTRAINT report_resolution_code_check
    CHECK (resolution_code IN ('corrected', 'explained'));
ALTER TABLE report DROP CONSTRAINT report_report_type_code_check;
ALTER TABLE report ADD CONSTRAINT report_report_type_code_check CHECK (report_type_code IN (
    'correction', 'missing_source', 'record_submission', 'right_of_reply'));
DROP INDEX report_reader_id_idx;
ALTER TABLE report DROP COLUMN sender_role_code;
ALTER TABLE report DROP COLUMN reader_id;
COMMENT ON TABLE report IS 'Private intake for a correction, missing document, record submission or right of reply. No reporter contact details.';
DROP TABLE feature_switch;
DROP TABLE work_rating;
DROP TABLE reader_session;
DROP TABLE reader_challenge;
DROP TABLE reader;
