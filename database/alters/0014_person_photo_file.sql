-- 0014: the public file name of a person's portrait (dev server, decision of 4 Dec 2026).
--
-- Portraits are stored as source records (licence unknown, publishable = false) and linked
-- through entity_image; decision D1 keeps them off the public API until the licence, credit
-- and permission are recorded. For the dev server the owner chose to show them now, so the
-- importer writes the media file name here and the person endpoint returns a link built from
-- the media site's base URL. pap_read already reads person_current, and a table-level SELECT
-- covers this new column, so no new grant is needed and source_record.archive_key stays closed.
-- Clear the column (or stop the importer writing it) to hide portraits again.

ALTER TABLE person_current ADD COLUMN photo_file text;
COMMENT ON COLUMN person_current.photo_file IS
    'File name of the portrait on the media site (<sha256>.<ext>). Set by the importer on the dev server before the photo permission (D1) is settled; leave empty to show no portrait.';
