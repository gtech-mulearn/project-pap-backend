-- Rollback 0021: party positions no longer point to shared party roles.
-- Refused while any party role exists: dropping the table would lose those records and the
-- claims that describe them would point at nothing.
DO $$
DECLARE
    n integer;
BEGIN
    SELECT count(*) INTO n FROM party_role;
    IF n > 0 THEN
        RAISE EXCEPTION '0021 rollback: % party_role row(s) exist; keep 0021', n;
    END IF;
END
$$;

DROP TRIGGER IF EXISTS party_position_entity_types ON party_position;
CREATE TRIGGER party_position_entity_types BEFORE INSERT OR UPDATE ON party_position
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('party_id', 'party', 'person_id', 'person');
DROP INDEX IF EXISTS party_position_party_role_id_idx;
ALTER TABLE party_position DROP COLUMN IF EXISTS party_role_id;
DROP TABLE IF EXISTS party_role;
