-- 0010: source records that are known only by a link (decision of 3 Dec 2026).
-- The research workbooks cite official documents by URL (Form 20 pages, SEC member pages,
-- ECI reports). Until the file is downloaded and archived, the record has no bytes, so no
-- SHA-256, archive key, size or media type. Such a record carries link_key instead:
-- the SHA-256 of '<original_url>#<citation title>', which is stable across re-imports.
-- When the file is archived, a NEW source_record keyed by the file's SHA-256 is created and
-- later claims cite it; the link-only record stays for the claims that already cite it.

ALTER TABLE source_record ALTER COLUMN sha256 DROP NOT NULL;
ALTER TABLE source_record ALTER COLUMN archive_key DROP NOT NULL;
ALTER TABLE source_record ALTER COLUMN media_type DROP NOT NULL;
ALTER TABLE source_record ALTER COLUMN size_bytes DROP NOT NULL;
ALTER TABLE source_record ADD COLUMN link_key bytea;
ALTER TABLE source_record ADD CONSTRAINT source_record_link_key_check
    CHECK (link_key IS NULL OR octet_length(link_key) = 32);
ALTER TABLE source_record ADD CONSTRAINT source_record_stored_or_linked_check
    CHECK ((sha256 IS NOT NULL AND archive_key IS NOT NULL AND media_type IS NOT NULL
            AND size_bytes IS NOT NULL AND link_key IS NULL)
        OR (sha256 IS NULL AND archive_key IS NULL AND size_bytes IS NULL
            AND link_key IS NOT NULL AND original_url IS NOT NULL));
ALTER TABLE source_record ADD CONSTRAINT source_record_link_key_key UNIQUE (state_code, link_key);
COMMENT ON COLUMN source_record.link_key IS
    'Link-only record (no stored file yet): SHA-256 of original_url#title. NULL once the record is a stored file.';
COMMENT ON TABLE source_record IS
    'Private. One record per exact stored bytes (SHA-256), or per cited link not yet archived (link_key). The public reads source_current.';

ALTER TABLE source_current ADD COLUMN is_archived boolean;
COMMENT ON COLUMN source_current.is_archived IS
    'false: known only by its link ("Link only, not yet archived"); true: a stored copy exists.';
