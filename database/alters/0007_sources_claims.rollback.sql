-- Rollback 0007: drop what 0007_sources_claims.sql created (later alters are rolled back first).

DROP TABLE IF EXISTS claim_event;
DROP TABLE IF EXISTS claim;
DROP TABLE IF EXISTS entity_image;
DROP TABLE IF EXISTS source_page_text;
DROP TABLE IF EXISTS source_current;
DROP TABLE IF EXISTS source_record;

DROP FUNCTION IF EXISTS pap_check_claim_chain();
