-- Rollback 0016.
COMMENT ON COLUMN person_current.photo_file IS
    'File name of the portrait on the media site (<sha256>.<ext>). Set by the importer on the dev server before the photo permission (D1) is settled; leave empty to show no portrait.';

DROP TRIGGER roles_kind_recheck ON roles;
DROP FUNCTION pap_recheck_role_kind();
DROP TRIGGER user_kind_recheck ON "user";
DROP FUNCTION pap_recheck_user_kind();

DROP TRIGGER claim_event_verify_current ON claim_event;
DROP FUNCTION pap_check_verify_current();

DROP TRIGGER boundary_frozen ON boundary;
DROP TRIGGER boundary_check ON boundary;
DROP FUNCTION pap_boundary_frozen();
DROP FUNCTION pap_check_boundary();
CREATE TRIGGER boundary_own_entity BEFORE INSERT OR UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('boundary', 'state_code');
CREATE TRIGGER boundary_entity_types BEFORE INSERT OR UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('place_id', 'state,district,constituency,local_body,ward');
CREATE TRIGGER boundary_frozen BEFORE UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_reject_column_change('place_id', 'geometry', 'geometry_sha256');

DROP TRIGGER affidavit_current_entity ON affidavit_current;
DROP TRIGGER affidavit_current_entity_types ON affidavit_current;
DROP TRIGGER election_current_entity ON election_current;
DROP TRIGGER fund_position_current_entity ON fund_position_current;
DROP TRIGGER fund_position_current_entity_types ON fund_position_current;
DROP TRIGGER fund_scheme_current_entity ON fund_scheme_current;
DROP TRIGGER fund_scheme_current_entity_types ON fund_scheme_current;
DROP TRIGGER loan_current_entity ON loan_current;
DROP TRIGGER loan_current_entity_types ON loan_current;
DROP TRIGGER office_term_current_entity ON office_term_current;
DROP TRIGGER office_term_current_entity_types ON office_term_current;
DROP TRIGGER organisation_current_entity ON organisation_current;
DROP TRIGGER organisation_current_entity_types ON organisation_current;
DROP TRIGGER party_current_entity ON party_current;
DROP TRIGGER person_current_entity ON person_current;
DROP TRIGGER person_current_entity_types ON person_current;
DROP TRIGGER place_current_entity ON place_current;
DROP TRIGGER place_current_entity_types ON place_current;
DROP TRIGGER promise_current_entity ON promise_current;
DROP TRIGGER promise_current_entity_types ON promise_current;
DROP TRIGGER source_current_entity ON source_current;
DROP TRIGGER source_current_entity_types ON source_current;
DROP TRIGGER work_current_entity ON work_current;
DROP TRIGGER work_current_entity_types ON work_current;
DROP FUNCTION pap_check_projection_entity();

REVOKE SELECT (source_kind_code, source_locator, schema_version) ON claim FROM pap_read;

DROP POLICY claim_event_public_read ON claim_event;
ALTER TABLE claim_event DISABLE ROW LEVEL SECURITY;
DROP POLICY claim_public_read ON claim;
ALTER TABLE claim DISABLE ROW LEVEL SECURITY;
