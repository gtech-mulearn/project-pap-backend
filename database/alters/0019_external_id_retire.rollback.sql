-- Rollback 0019: official ID mappings can no longer be retired.
-- Refused while any mapping is retired or was added by staff: dropping the columns would lose
-- that history, and a retired row would come back to life.
DO $$
DECLARE
    n integer;
BEGIN
    SELECT count(*) INTO n FROM external_id
        WHERE retired_at IS NOT NULL OR source_record_id IS NOT NULL OR reason IS NOT NULL;
    IF n > 0 THEN
        RAISE EXCEPTION '0019 rollback: % external_id row(s) are retired or staff-added; keep 0019', n;
    END IF;
END
$$;

DROP TRIGGER IF EXISTS external_id_source_type ON external_id;
DROP TRIGGER IF EXISTS external_id_no_delete ON external_id;
DROP TRIGGER IF EXISTS external_id_retire_only ON external_id;
DROP FUNCTION IF EXISTS pap_external_id_retire_only();
DROP INDEX IF EXISTS external_id_source_record_id_idx;
DROP INDEX IF EXISTS external_id_live_key;
ALTER TABLE external_id
    ADD CONSTRAINT external_id_key UNIQUE (state_code, system_code, scope_key, external_key, entity_id);
ALTER TABLE external_id
    DROP CONSTRAINT IF EXISTS external_id_retired_check,
    DROP CONSTRAINT IF EXISTS external_id_retired_by_fkey,
    DROP CONSTRAINT IF EXISTS external_id_source_record_id_fkey;
ALTER TABLE external_id
    DROP COLUMN retired_reason,
    DROP COLUMN retired_by,
    DROP COLUMN retired_at,
    DROP COLUMN reason,
    DROP COLUMN source_record_id;
COMMENT ON TABLE external_id IS 'Mapping of an external identifier (LGD, SEC, ECI, Sansad, Wikidata, K-SMART, OCD alias) to a PAP identity.';
