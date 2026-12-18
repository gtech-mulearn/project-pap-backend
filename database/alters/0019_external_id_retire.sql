-- 0019: retire a wrong official ID mapping instead of deleting it (17 Dec 2026).
--
-- external_id maps an outside identifier (LGD, SEC, ECI, Sansad, Wikidata, an order number)
-- to a PAP record. Until now a row could only be added. A wrong mapping (an LGD code put on
-- the wrong local body) is a join key that sends data to the wrong place, so staff must be
-- able to take it out, but identifiers are never deleted (rule 7): the row is *retired*.
--
-- * retired_at / retired_by / retired_reason: set together, once. A retired row never comes
--   back (a trigger refuses the update); to map the key again, staff add a new row, so the
--   history keeps both.
-- * Every lookup reads live rows only (retired_at IS NULL).
-- * The old unique key becomes a partial unique index over live rows, so a re-added mapping
--   can sit beside its retired predecessor.
-- * A loader that meets a mapping staff retired does not add it again (pap/ingest/ledger.py
--   checks for a retired row first): an editor's decision survives a reload.
-- * source_record_id / reason: where a mapping added by staff comes from and why (rule 1).
--   Loader rows leave them empty (their source is the batch's).

ALTER TABLE external_id
    ADD COLUMN source_record_id uuid,
    ADD COLUMN reason jsonb,
    ADD COLUMN retired_at timestamptz,
    ADD COLUMN retired_by uuid,
    ADD COLUMN retired_reason jsonb;

ALTER TABLE external_id
    ADD CONSTRAINT external_id_source_record_id_fkey
        FOREIGN KEY (source_record_id) REFERENCES entity(id),
    ADD CONSTRAINT external_id_retired_by_fkey FOREIGN KEY (retired_by) REFERENCES "user"(id),
    ADD CONSTRAINT external_id_retired_check CHECK (
        (retired_at IS NULL) = (retired_by IS NULL)
        AND (retired_at IS NULL) = (retired_reason IS NULL)
    );

ALTER TABLE external_id DROP CONSTRAINT external_id_key;
CREATE UNIQUE INDEX external_id_live_key
    ON external_id (state_code, system_code, scope_key, external_key, entity_id)
    WHERE retired_at IS NULL;
CREATE INDEX external_id_source_record_id_idx ON external_id (source_record_id);

CREATE FUNCTION pap_external_id_retire_only() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.retired_at IS NOT NULL THEN
        RAISE EXCEPTION 'external_id %: a retired mapping cannot change', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (NEW.state_code, NEW.entity_id, NEW.system_code, NEW.scope_key, NEW.external_key,
        NEW.source_record_id, NEW.reason)
        IS DISTINCT FROM
       (OLD.state_code, OLD.entity_id, OLD.system_code, OLD.scope_key, OLD.external_key,
        OLD.source_record_id, OLD.reason) THEN
        RAISE EXCEPTION 'external_id %: only retirement may change a mapping', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_external_id_retire_only() IS
    'BEFORE UPDATE on external_id: the only allowed change is retiring a live row, once.';

CREATE TRIGGER external_id_retire_only BEFORE UPDATE ON external_id
    FOR EACH ROW EXECUTE FUNCTION pap_external_id_retire_only();
CREATE TRIGGER external_id_no_delete BEFORE DELETE ON external_id
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();
CREATE TRIGGER external_id_source_type BEFORE INSERT OR UPDATE ON external_id
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

COMMENT ON COLUMN external_id.retired_at IS
    'When staff retired this mapping (wrong or no longer valid). Lookups ignore retired rows.';
COMMENT ON COLUMN external_id.retired_reason IS 'Why it was retired: a language map.';
COMMENT ON COLUMN external_id.source_record_id IS
    'The document a staff-added mapping comes from (empty for loader rows).';
COMMENT ON TABLE external_id IS
    'Mapping of an external identifier (LGD, SEC, ECI, Sansad, Wikidata, K-SMART, OCD alias) to a PAP identity. Rows are never deleted: a wrong mapping is retired.';
