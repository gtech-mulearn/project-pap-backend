-- Rollback 0002: drop what 0002_foundation.sql created (later alters are rolled back first).

DROP TABLE IF EXISTS user_link_role;
DROP TABLE IF EXISTS roles;
DROP TABLE IF EXISTS "user";

DROP FUNCTION IF EXISTS pap_check_user_role();

-- Restore the original schema_history shape (the tools' HISTORY_DDL).
CREATE TABLE schema_history_prev (
    version char(4) PRIMARY KEY,
    name text NOT NULL,
    checksum char(64) NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now(),
    applied_by text NOT NULL DEFAULT current_user
);
INSERT INTO schema_history_prev (version, name, checksum, applied_at, applied_by)
SELECT version, name, checksum, created_at, created_by FROM schema_history ORDER BY version;
DROP TABLE schema_history;
ALTER TABLE schema_history_prev RENAME TO schema_history;
ALTER INDEX schema_history_prev_pkey RENAME TO schema_history_pkey;
COMMENT ON TABLE schema_history IS
    'One row per applied database/alters file. Updated with the alter in the same transaction.';

DROP FUNCTION IF EXISTS pap_create_state_partition(text);
DROP FUNCTION IF EXISTS pap_check_entity_types();
DROP FUNCTION IF EXISTS pap_check_own_entity();
DROP FUNCTION IF EXISTS pap_reject_column_change();
DROP FUNCTION IF EXISTS pap_reject_change();
DROP FUNCTION IF EXISTS pap_audit_update();
DROP FUNCTION IF EXISTS pap_current_user_id();
DROP FUNCTION IF EXISTS pap_uuidv7();
