-- 0003: the shared ID registry (entity), states, vocabularies and places.
-- entity.state_code -> state is DEFERRABLE INITIALLY DEFERRED because a state's own registry
-- row is inserted in the same transaction as the state row.
-- Identity tables are not partitioned (PK id); state_code is their fixed routing key.

-- entity
CREATE TABLE entity (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    public_id text NOT NULL,
    entity_type_code text NOT NULL,
    state_code text NOT NULL,
    CONSTRAINT entity_pkey PRIMARY KEY (id),
    CONSTRAINT entity_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT entity_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT entity_public_id_key UNIQUE (public_id),
    CONSTRAINT entity_public_id_check CHECK (public_id <> ''),
    CONSTRAINT entity_entity_type_code_check CHECK (entity_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT entity_state_code_check CHECK (state_code ~ '^[a-z]{2}$')
);
COMMENT ON TABLE entity IS 'Shared registry for civic identities and sources. public_id is the permanent national ID (OCD division, pap-person:, pap-src:sha256:, ...). Never deleted or reused.';
CREATE INDEX entity_entity_type_code_idx ON entity (entity_type_code);
CREATE INDEX entity_state_code_idx ON entity (state_code);
CREATE TRIGGER entity_audit BEFORE UPDATE ON entity
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER entity_frozen BEFORE UPDATE ON entity
    FOR EACH ROW EXECUTE FUNCTION pap_reject_column_change('public_id', 'entity_type_code', 'state_code');

-- state
CREATE TABLE state (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    CONSTRAINT state_pkey PRIMARY KEY (id),
    CONSTRAINT state_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT state_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT state_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT state_state_code_key UNIQUE (state_code),
    CONSTRAINT state_state_code_check CHECK (state_code ~ '^[a-z]{2}$')
);
COMMENT ON TABLE state IS 'One row per state or union territory, plus state_code = ''in'' for national-scope records.';
CREATE TRIGGER state_audit BEFORE UPDATE ON state
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER state_own_entity BEFORE INSERT OR UPDATE ON state
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('state', 'state_code');
CREATE TRIGGER state_frozen BEFORE UPDATE ON state
    FOR EACH ROW EXECUTE FUNCTION pap_reject_column_change('state_code');

-- vocabulary_term
CREATE TABLE vocabulary_term (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    vocabulary_code text NOT NULL,
    state_code text,
    term_code text NOT NULL,
    label jsonb NOT NULL,
    parent_term_code text,
    sort_order integer,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT vocabulary_term_pkey PRIMARY KEY (id),
    CONSTRAINT vocabulary_term_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT vocabulary_term_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT vocabulary_term_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT vocabulary_term_key UNIQUE NULLS NOT DISTINCT (vocabulary_code, state_code, term_code),
    CONSTRAINT vocabulary_term_vocabulary_code_check CHECK (vocabulary_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT vocabulary_term_term_code_check CHECK (term_code ~ '^[a-z0-9][a-z0-9_]*$'),
    CONSTRAINT vocabulary_term_parent_term_code_check CHECK (parent_term_code ~ '^[a-z0-9][a-z0-9_]*$')
);
COMMENT ON TABLE vocabulary_term IS 'Allowed value for a *_code column. National terms have no state_code; state-pack terms set it.';
CREATE TRIGGER vocabulary_term_audit BEFORE UPDATE ON vocabulary_term
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- district
CREATE TABLE district (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    lgd_code text NOT NULL,
    CONSTRAINT district_pkey PRIMARY KEY (id),
    CONSTRAINT district_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT district_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT district_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT district_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT district_key UNIQUE (state_code, lgd_code),
    CONSTRAINT district_lgd_code_check CHECK (lgd_code ~ '^[0-9A-Za-z]+$')
);
COMMENT ON TABLE district IS 'District. Its OCD ID includes the LGD district code.';
CREATE TRIGGER district_audit BEFORE UPDATE ON district
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER district_own_entity BEFORE INSERT OR UPDATE ON district
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('district', 'state_code');

-- constituency
CREATE TABLE constituency (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    seat_type_code text NOT NULL,
    eci_number integer NOT NULL,
    delimitation_year smallint NOT NULL,
    CONSTRAINT constituency_pkey PRIMARY KEY (id),
    CONSTRAINT constituency_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT constituency_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT constituency_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT constituency_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT constituency_key UNIQUE (state_code, seat_type_code, delimitation_year, eci_number),
    CONSTRAINT constituency_seat_type_code_check CHECK (seat_type_code IN ('pc', 'ac')),
    CONSTRAINT constituency_eci_number_check CHECK (eci_number > 0),
    CONSTRAINT constituency_delimitation_year_check CHECK (delimitation_year BETWEEN 1950 AND 2100)
);
COMMENT ON TABLE constituency IS 'One Lok Sabha (pc) or Assembly (ac) seat per delimitation version.';
CREATE TRIGGER constituency_audit BEFORE UPDATE ON constituency
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER constituency_own_entity BEFORE INSERT OR UPDATE ON constituency
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('constituency', 'state_code');

-- local_body_type
CREATE TABLE local_body_type (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    code text NOT NULL,
    label jsonb NOT NULL,
    CONSTRAINT local_body_type_pkey PRIMARY KEY (id),
    CONSTRAINT local_body_type_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT local_body_type_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT local_body_type_code_key UNIQUE (code),
    CONSTRAINT local_body_type_code_check CHECK (code IN ('gp', 'bp', 'dp', 'mty', 'mcorp'))
);
COMMENT ON TABLE local_body_type IS 'Local government tier codes. State-specific labels are vocabulary_term rows.';
CREATE TRIGGER local_body_type_audit BEFORE UPDATE ON local_body_type
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- local_body
CREATE TABLE local_body (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    type_code text NOT NULL,
    lgd_code text NOT NULL,
    CONSTRAINT local_body_pkey PRIMARY KEY (id),
    CONSTRAINT local_body_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT local_body_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT local_body_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT local_body_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT local_body_type_code_fkey FOREIGN KEY (type_code) REFERENCES local_body_type(code),
    CONSTRAINT local_body_key UNIQUE (state_code, type_code, lgd_code),
    CONSTRAINT local_body_type_code_check CHECK (type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT local_body_lgd_code_check CHECK (lgd_code ~ '^[0-9A-Za-z]+$')
);
COMMENT ON TABLE local_body IS 'Local body. Hangs directly under the state; district membership is dated in local_body_district.';
CREATE TRIGGER local_body_audit BEFORE UPDATE ON local_body
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER local_body_own_entity BEFORE INSERT OR UPDATE ON local_body
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('local_body', 'state_code');

-- ward
CREATE TABLE ward (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    local_body_id uuid NOT NULL,
    delimitation_year smallint NOT NULL,
    ward_number integer NOT NULL,
    CONSTRAINT ward_pkey PRIMARY KEY (id),
    CONSTRAINT ward_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT ward_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT ward_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT ward_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT ward_local_body_id_fkey FOREIGN KEY (local_body_id) REFERENCES entity(id),
    CONSTRAINT ward_key UNIQUE (state_code, local_body_id, delimitation_year, ward_number),
    CONSTRAINT ward_delimitation_year_check CHECK (delimitation_year BETWEEN 1950 AND 2100),
    CONSTRAINT ward_ward_number_check CHECK (ward_number > 0)
);
COMMENT ON TABLE ward IS 'Ward in one delimitation map. Join across terms on the ward ID, never the number.';
CREATE TRIGGER ward_audit BEFORE UPDATE ON ward
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER ward_own_entity BEFORE INSERT OR UPDATE ON ward
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('ward', 'state_code');
CREATE TRIGGER ward_entity_types BEFORE INSERT OR UPDATE ON ward
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('local_body_id', 'local_body');

-- boundary
CREATE TABLE boundary (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    place_id uuid NOT NULL,
    version_key text NOT NULL,
    geometry geometry(MultiPolygon,4326) NOT NULL,
    geometry_sha256 bytea NOT NULL,
    CONSTRAINT boundary_pkey PRIMARY KEY (id),
    CONSTRAINT boundary_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT boundary_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT boundary_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT boundary_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT boundary_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT boundary_key UNIQUE (state_code, place_id, version_key),
    CONSTRAINT boundary_geometry_check CHECK (ST_IsValid(geometry)),
    CONSTRAINT boundary_geometry_sha256_check CHECK (octet_length(geometry_sha256) = 32)
);
COMMENT ON TABLE boundary IS 'One immutable sourced geometry version of a place.';
CREATE INDEX boundary_geometry_idx ON boundary USING gist (geometry);
CREATE TRIGGER boundary_audit BEFORE UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER boundary_own_entity BEFORE INSERT OR UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('boundary', 'state_code');
CREATE TRIGGER boundary_entity_types BEFORE INSERT OR UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('place_id', 'state,district,constituency,local_body,ward');
CREATE TRIGGER boundary_frozen BEFORE UPDATE ON boundary
    FOR EACH ROW EXECUTE FUNCTION pap_reject_column_change('place_id', 'geometry', 'geometry_sha256');

-- place_overlap
CREATE TABLE place_overlap (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    place_id uuid NOT NULL,
    assembly_seat_id uuid NOT NULL,
    mapping_key text NOT NULL,
    place_boundary_id uuid,
    seat_boundary_id uuid,
    CONSTRAINT place_overlap_pkey PRIMARY KEY (id),
    CONSTRAINT place_overlap_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT place_overlap_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT place_overlap_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT place_overlap_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT place_overlap_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT place_overlap_assembly_seat_id_fkey FOREIGN KEY (assembly_seat_id) REFERENCES entity(id),
    CONSTRAINT place_overlap_place_boundary_id_fkey FOREIGN KEY (place_boundary_id) REFERENCES entity(id),
    CONSTRAINT place_overlap_seat_boundary_id_fkey FOREIGN KEY (seat_boundary_id) REFERENCES entity(id),
    CONSTRAINT place_overlap_key UNIQUE (state_code, place_id, assembly_seat_id, mapping_key)
);
COMMENT ON TABLE place_overlap IS 'Dated mapping of a ward or local body to an Assembly segment. Shares are calculated in a view.';
CREATE INDEX place_overlap_assembly_seat_id_idx ON place_overlap (assembly_seat_id);
CREATE INDEX place_overlap_place_boundary_id_idx ON place_overlap (place_boundary_id);
CREATE INDEX place_overlap_seat_boundary_id_idx ON place_overlap (seat_boundary_id);
CREATE TRIGGER place_overlap_audit BEFORE UPDATE ON place_overlap
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER place_overlap_own_entity BEFORE INSERT OR UPDATE ON place_overlap
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('place_overlap', 'state_code');
CREATE TRIGGER place_overlap_entity_types BEFORE INSERT OR UPDATE ON place_overlap
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('place_id', 'ward,local_body', 'assembly_seat_id', 'constituency', 'place_boundary_id', 'boundary', 'seat_boundary_id', 'boundary');

-- local_body_district
CREATE TABLE local_body_district (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    local_body_id uuid NOT NULL,
    district_id uuid NOT NULL,
    assignment_key text NOT NULL,
    CONSTRAINT local_body_district_pkey PRIMARY KEY (id),
    CONSTRAINT local_body_district_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT local_body_district_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT local_body_district_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT local_body_district_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT local_body_district_local_body_id_fkey FOREIGN KEY (local_body_id) REFERENCES entity(id),
    CONSTRAINT local_body_district_district_id_fkey FOREIGN KEY (district_id) REFERENCES entity(id),
    CONSTRAINT local_body_district_key UNIQUE (state_code, local_body_id, district_id, assignment_key)
);
COMMENT ON TABLE local_body_district IS 'Dated assignment of a local body to a district.';
CREATE INDEX local_body_district_district_id_idx ON local_body_district (district_id);
CREATE TRIGGER local_body_district_audit BEFORE UPDATE ON local_body_district
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER local_body_district_own_entity BEFORE INSERT OR UPDATE ON local_body_district
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('local_body_district', 'state_code');
CREATE TRIGGER local_body_district_entity_types BEFORE INSERT OR UPDATE ON local_body_district
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('local_body_id', 'local_body', 'district_id', 'district');

-- pin_code_ward
CREATE TABLE pin_code_ward (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    pin_code text NOT NULL,
    ward_id uuid NOT NULL,
    CONSTRAINT pin_code_ward_pkey PRIMARY KEY (id),
    CONSTRAINT pin_code_ward_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT pin_code_ward_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT pin_code_ward_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT pin_code_ward_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT pin_code_ward_ward_id_fkey FOREIGN KEY (ward_id) REFERENCES entity(id),
    CONSTRAINT pin_code_ward_key UNIQUE (state_code, pin_code, ward_id),
    CONSTRAINT pin_code_ward_pin_code_check CHECK (pin_code ~ '^[1-9][0-9]{5}$')
);
COMMENT ON TABLE pin_code_ward IS 'One PIN code to ward mapping. A PIN code can return several wards.';
CREATE INDEX pin_code_ward_ward_id_idx ON pin_code_ward (ward_id);
CREATE TRIGGER pin_code_ward_audit BEFORE UPDATE ON pin_code_ward
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER pin_code_ward_own_entity BEFORE INSERT OR UPDATE ON pin_code_ward
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('pin_code_ward', 'state_code');
CREATE TRIGGER pin_code_ward_entity_types BEFORE INSERT OR UPDATE ON pin_code_ward
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('ward_id', 'ward');

-- place_current
CREATE TABLE place_current (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    entity_id uuid NOT NULL,
    public_id text NOT NULL,
    as_of_date date NOT NULL,
    fact_refs jsonb DEFAULT '{}'::jsonb NOT NULL,
    place_type_code text,
    name jsonb,
    slug text,
    lgd_code text,
    eci_number integer,
    seat_type_code text,
    local_body_type_code text,
    ward_number integer,
    delimitation_year smallint,
    reservation_code text,
    local_body_id uuid,
    district_ids uuid[],
    parent_pc_id uuid,
    boundary_id uuid,
    effective_from date,
    effective_to date,
    CONSTRAINT place_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT place_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT place_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT place_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT place_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT place_current_local_body_id_fkey FOREIGN KEY (local_body_id) REFERENCES entity(id),
    CONSTRAINT place_current_parent_pc_id_fkey FOREIGN KEY (parent_pc_id) REFERENCES entity(id),
    CONSTRAINT place_current_boundary_id_fkey FOREIGN KEY (boundary_id) REFERENCES entity(id),
    CONSTRAINT place_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT place_current_place_type_code_check CHECK (place_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT place_current_lgd_code_check CHECK (lgd_code ~ '^[0-9A-Za-z]+$'),
    CONSTRAINT place_current_seat_type_code_check CHECK (seat_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT place_current_local_body_type_code_check CHECK (local_body_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT place_current_reservation_code_check CHECK (reservation_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE place_current IS 'Published projection: latest public version of each place.';
CREATE INDEX place_current_local_body_id_idx ON place_current (local_body_id);
CREATE INDEX place_current_parent_pc_id_idx ON place_current (parent_pc_id);
CREATE INDEX place_current_boundary_id_idx ON place_current (boundary_id);
CREATE INDEX place_current_public_id_idx ON place_current (public_id);
CREATE TRIGGER place_current_audit BEFORE UPDATE ON place_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

CREATE TRIGGER entity_no_delete BEFORE DELETE ON entity
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

ALTER TABLE entity ADD CONSTRAINT entity_state_code_fkey
    FOREIGN KEY (state_code) REFERENCES state(state_code) DEFERRABLE INITIALLY DEFERRED;

ALTER TABLE user_link_role ADD CONSTRAINT user_link_role_state_code_fkey
    FOREIGN KEY (state_code) REFERENCES state(state_code);
ALTER TABLE user_link_role ADD CONSTRAINT user_link_role_district_id_fkey
    FOREIGN KEY (district_id) REFERENCES entity(id);
CREATE INDEX user_link_role_district_id_idx ON user_link_role (district_id);
CREATE TRIGGER user_link_role_entity_types BEFORE INSERT OR UPDATE ON user_link_role
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('district_id', 'district');

-- Partitions of the new partitioned tables for every state already registered.
SELECT pap_create_state_partition(state_code) FROM state ORDER BY state_code;
