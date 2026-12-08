-- 0016: fixes from the 5 Dec 2026 review of dev.sql.
--
--  1. Row-level security: the public read login (pap_read) sees only claims marked
--     publishable, and only the events of those claims. Link-only sources (rule 10) no longer
--     depend on every query remembering the filter. Owners and the importer bypass it.
--  2. pap_read may also read claim.source_kind_code, source_locator and schema_version
--     (the label and page citation every published value needs). The hash chain stays closed.
--  3. Projection tables (*_current) get the same registry checks the identity tables have:
--     entity_id is an entity of the right type and state_code equals its routing key.
--  4. boundary: the three generic triggers serialised the whole row, geometry included, to
--     JSON on every write. Replaced by two triggers that read the columns directly.
--  5. A 'verified' event is refused on a claim that has been superseded.
--  6. Changing user.account_kind_code or roles.is_service_role re-checks the existing role
--     links (service accounts hold service roles only).
--  7. person_current.photo_file comment: dev server only until decision D1.

-- 1. Row-level security for the public login.
ALTER TABLE claim ENABLE ROW LEVEL SECURITY;
CREATE POLICY claim_public_read ON claim FOR SELECT TO pap_read USING (publishable);
COMMENT ON POLICY claim_public_read ON claim IS 'The public read login sees published claims only (link-only sources stay closed).';

ALTER TABLE claim_event ENABLE ROW LEVEL SECURITY;
CREATE POLICY claim_event_public_read ON claim_event FOR SELECT TO pap_read
    USING (EXISTS (
        SELECT 1 FROM claim c
         WHERE c.id = claim_event.claim_id AND c.state_code = claim_event.state_code
    ));
COMMENT ON POLICY claim_event_public_read ON claim_event IS 'Events of published claims only (the claim policy filters the subquery).';

-- 2. Citation columns for the public login.
GRANT SELECT (source_kind_code, source_locator, schema_version) ON claim TO pap_read;

-- 3. Projection checks. One function reads the columns directly (every projection has
--    entity_id and state_code), so no row is serialised.
CREATE FUNCTION pap_check_projection_entity() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    e record;
BEGIN
    SELECT entity_type_code, state_code INTO e FROM entity WHERE id = NEW.entity_id;
    IF NOT FOUND OR NOT e.entity_type_code = ANY (string_to_array(TG_ARGV[0], ',')) THEN
        RAISE EXCEPTION '%.entity_id must be an entity of type % (got %)', TG_TABLE_NAME, TG_ARGV[0],
            coalesce(e.entity_type_code, 'no entity row')
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF e.state_code IS DISTINCT FROM NEW.state_code THEN
        RAISE EXCEPTION '%.state_code must equal the registry state_code %', TG_TABLE_NAME, e.state_code
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_projection_entity() IS 'Projection tables: entity_id is a registry entity of one of the listed types, and state_code is its routing key.';

CREATE TRIGGER affidavit_current_entity BEFORE INSERT OR UPDATE ON affidavit_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('affidavit');
CREATE TRIGGER affidavit_current_entity_types BEFORE INSERT OR UPDATE ON affidavit_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('candidacy_id', 'candidacy', 'source_record_id', 'source_record');
CREATE TRIGGER election_current_entity BEFORE INSERT OR UPDATE ON election_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('election');
CREATE TRIGGER fund_position_current_entity BEFORE INSERT OR UPDATE ON fund_position_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('fund_position');
CREATE TRIGGER fund_position_current_entity_types BEFORE INSERT OR UPDATE ON fund_position_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('scheme_id', 'fund_scheme');
CREATE TRIGGER fund_scheme_current_entity BEFORE INSERT OR UPDATE ON fund_scheme_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('fund_scheme');
CREATE TRIGGER fund_scheme_current_entity_types BEFORE INSERT OR UPDATE ON fund_scheme_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('administering_org_id', 'organisation', 'rules_source_id', 'source_record');
CREATE TRIGGER loan_current_entity BEFORE INSERT OR UPDATE ON loan_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('loan');
CREATE TRIGGER loan_current_entity_types BEFORE INSERT OR UPDATE ON loan_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('borrower_local_body_id', 'local_body', 'lender_org_id', 'organisation');
CREATE TRIGGER office_term_current_entity BEFORE INSERT OR UPDATE ON office_term_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('office_term');
CREATE TRIGGER office_term_current_entity_types BEFORE INSERT OR UPDATE ON office_term_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('post_id', 'post', 'person_id', 'person', 'party_id', 'party,front', 'legislature_term_id', 'legislature_term');
CREATE TRIGGER organisation_current_entity BEFORE INSERT OR UPDATE ON organisation_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('organisation');
CREATE TRIGGER organisation_current_entity_types BEFORE INSERT OR UPDATE ON organisation_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('parent_org_id', 'organisation');
CREATE TRIGGER party_current_entity BEFORE INSERT OR UPDATE ON party_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('party,front');
CREATE TRIGGER person_current_entity BEFORE INSERT OR UPDATE ON person_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('person');
CREATE TRIGGER person_current_entity_types BEFORE INSERT OR UPDATE ON person_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('photo_source_id', 'source_record');
CREATE TRIGGER place_current_entity BEFORE INSERT OR UPDATE ON place_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('state,district,constituency,local_body,ward');
CREATE TRIGGER place_current_entity_types BEFORE INSERT OR UPDATE ON place_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('local_body_id', 'local_body', 'parent_pc_id', 'constituency', 'boundary_id', 'boundary');
CREATE TRIGGER promise_current_entity BEFORE INSERT OR UPDATE ON promise_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('promise');
CREATE TRIGGER promise_current_entity_types BEFORE INSERT OR UPDATE ON promise_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('manifesto_id', 'manifesto', 'department_id', 'organisation');
CREATE TRIGGER source_current_entity BEFORE INSERT OR UPDATE ON source_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('source_record');
CREATE TRIGGER source_current_entity_types BEFORE INSERT OR UPDATE ON source_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('issuer_org_id', 'organisation');
CREATE TRIGGER work_current_entity BEFORE INSERT OR UPDATE ON work_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_projection_entity('work');
CREATE TRIGGER work_current_entity_types BEFORE INSERT OR UPDATE ON work_current
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('scheme_id', 'fund_scheme', 'department_id', 'organisation', 'implementing_org_id', 'organisation', 'proposed_by_person_id', 'person');

-- 4. boundary: no row serialisation.
DROP TRIGGER boundary_own_entity ON boundary;
DROP TRIGGER boundary_entity_types ON boundary;
DROP TRIGGER boundary_frozen ON boundary;

CREATE FUNCTION pap_check_boundary() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    e record;
    place_type text;
BEGIN
    SELECT entity_type_code, state_code INTO e FROM entity WHERE id = NEW.id;
    IF NOT FOUND OR e.entity_type_code <> 'boundary' THEN
        RAISE EXCEPTION 'boundary.id must be an entity of type boundary (got %)',
            coalesce(e.entity_type_code, 'no entity row')
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF e.state_code IS DISTINCT FROM NEW.state_code THEN
        RAISE EXCEPTION 'boundary.state_code must equal the registry state_code %', e.state_code
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT entity_type_code INTO place_type FROM entity WHERE id = NEW.place_id;
    IF place_type IS NULL OR place_type NOT IN ('state', 'district', 'constituency', 'local_body', 'ward') THEN
        RAISE EXCEPTION 'boundary.place_id must reference an entity of type state,district,constituency,local_body,ward (got %)',
            coalesce(place_type, 'none')
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_boundary() IS 'boundary: id is a boundary entity of the row''s state, place_id is a place. Reads columns directly so the geometry is never serialised.';

CREATE FUNCTION pap_boundary_frozen() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.place_id IS DISTINCT FROM NEW.place_id
       OR OLD.geometry_sha256 IS DISTINCT FROM NEW.geometry_sha256
       OR OLD.geometry::bytea IS DISTINCT FROM NEW.geometry::bytea THEN
        RAISE EXCEPTION 'boundary.% cannot change once written',
            CASE WHEN OLD.place_id IS DISTINCT FROM NEW.place_id THEN 'place_id'
                 WHEN OLD.geometry_sha256 IS DISTINCT FROM NEW.geometry_sha256 THEN 'geometry_sha256'
                 ELSE 'geometry' END
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_boundary_frozen() IS 'BEFORE UPDATE on boundary: place_id, geometry and its hash are immutable.';

CREATE TRIGGER boundary_check BEFORE INSERT OR UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_check_boundary();
CREATE TRIGGER boundary_frozen BEFORE UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_boundary_frozen();

-- 5. No verifying a claim that has been superseded.
CREATE FUNCTION pap_check_verify_current() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.event_type_code = 'verified' AND EXISTS (
        SELECT 1 FROM claim s
         WHERE s.state_code = NEW.state_code AND s.supersedes_claim_id = NEW.claim_id
    ) THEN
        RAISE EXCEPTION 'claim % has been superseded; verify the current claim instead', NEW.claim_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_verify_current() IS 'BEFORE INSERT on claim_event: a verified event is refused on a superseded claim.';
CREATE TRIGGER claim_event_verify_current BEFORE INSERT ON claim_event
    FOR EACH ROW EXECUTE FUNCTION pap_check_verify_current();

-- 6. Re-check role links when the account kind or the role kind changes.
CREATE FUNCTION pap_recheck_user_kind() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM user_link_role l JOIN roles r ON r.id = l.role_id
         WHERE l.user_id = NEW.id AND l.revoked_at IS NULL
           AND (NEW.account_kind_code = 'service') IS DISTINCT FROM r.is_service_role
    ) THEN
        RAISE EXCEPTION 'user % holds roles that a % account cannot hold; revoke them first',
            NEW.id, NEW.account_kind_code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_recheck_user_kind() IS 'AFTER UPDATE OF account_kind_code on "user": active role links must still fit the account kind.';
CREATE TRIGGER user_kind_recheck AFTER UPDATE OF account_kind_code ON "user"
    FOR EACH ROW EXECUTE FUNCTION pap_recheck_user_kind();

CREATE FUNCTION pap_recheck_role_kind() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM user_link_role l JOIN "user" u ON u.id = l.user_id
         WHERE l.role_id = NEW.id AND l.revoked_at IS NULL
           AND (u.account_kind_code = 'service') IS DISTINCT FROM NEW.is_service_role
    ) THEN
        RAISE EXCEPTION 'role % is held by accounts of the other kind; revoke those links first', NEW.code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_recheck_role_kind() IS 'AFTER UPDATE OF is_service_role on roles: active role links must still fit the role kind.';
CREATE TRIGGER roles_kind_recheck AFTER UPDATE OF is_service_role ON roles
    FOR EACH ROW EXECUTE FUNCTION pap_recheck_role_kind();

-- 7. Photo comment.
COMMENT ON COLUMN person_current.photo_file IS
    'File name of the portrait on the media site (<sha256>.<ext>). Dev server only until decision D1 (licence, credit, permission) is settled: production loads must not pass --photos, and this column stays empty there.';
