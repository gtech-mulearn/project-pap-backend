-- Rollback of 0010. Fails if link-only source records exist (their NULL sha256 cannot be
-- restored); delete those rows first in dev, never in production.
ALTER TABLE source_current DROP COLUMN is_archived;

COMMENT ON TABLE source_record IS
    'Private. One record per exact stored bytes (SHA-256). The public reads source_current.';
ALTER TABLE source_record DROP CONSTRAINT source_record_link_key_key;
ALTER TABLE source_record DROP CONSTRAINT source_record_stored_or_linked_check;
ALTER TABLE source_record DROP CONSTRAINT source_record_link_key_check;
ALTER TABLE source_record DROP COLUMN link_key;
ALTER TABLE source_record ALTER COLUMN size_bytes SET NOT NULL;
ALTER TABLE source_record ALTER COLUMN media_type SET NOT NULL;
ALTER TABLE source_record ALTER COLUMN archive_key SET NOT NULL;
ALTER TABLE source_record ALTER COLUMN sha256 SET NOT NULL;
