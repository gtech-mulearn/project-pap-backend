-- Rollback 0003: drop what 0003_registry_and_places.sql created (later alters are rolled back first).

ALTER TABLE entity DROP CONSTRAINT IF EXISTS entity_state_code_fkey;
DROP TRIGGER IF EXISTS user_link_role_entity_types ON user_link_role;
DROP INDEX IF EXISTS user_link_role_district_id_idx;
ALTER TABLE user_link_role DROP CONSTRAINT IF EXISTS user_link_role_district_id_fkey;
ALTER TABLE user_link_role DROP CONSTRAINT IF EXISTS user_link_role_state_code_fkey;

DROP TABLE IF EXISTS place_current;
DROP TABLE IF EXISTS pin_code_ward;
DROP TABLE IF EXISTS local_body_district;
DROP TABLE IF EXISTS place_overlap;
DROP TABLE IF EXISTS boundary;
DROP TABLE IF EXISTS ward;
DROP TABLE IF EXISTS local_body;
DROP TABLE IF EXISTS local_body_type;
DROP TABLE IF EXISTS constituency;
DROP TABLE IF EXISTS district;
DROP TABLE IF EXISTS vocabulary_term;
DROP TABLE IF EXISTS state;
DROP TABLE IF EXISTS entity;
