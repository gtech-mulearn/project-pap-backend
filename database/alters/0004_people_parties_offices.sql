-- 0004: people, posts, office terms, legislature and council terms, parties, fronts,
-- party positions, and their published projections.
-- person_match_input.import_row_id gets its FK in 0008 (import tables).

-- person
CREATE TABLE person (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    CONSTRAINT person_pkey PRIMARY KEY (id),
    CONSTRAINT person_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT person_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT person_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT person_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code)
);
COMMENT ON TABLE person IS 'One identity per person across all offices and elections. Profile facts are claims.';
CREATE TRIGGER person_audit BEFORE UPDATE ON person
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER person_own_entity BEFORE INSERT OR UPDATE ON person
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('person', 'state_code');

-- person_link
CREATE TABLE person_link (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    person_id uuid NOT NULL,
    link_kind_code text NOT NULL,
    link_key text NOT NULL,
    CONSTRAINT person_link_pkey PRIMARY KEY (id),
    CONSTRAINT person_link_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT person_link_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT person_link_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT person_link_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT person_link_person_id_fkey FOREIGN KEY (person_id) REFERENCES entity(id),
    CONSTRAINT person_link_key UNIQUE (state_code, person_id, link_kind_code, link_key),
    CONSTRAINT person_link_link_kind_code_check CHECK (link_kind_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE person_link IS 'One public link for a person (official website or profile page, social media, Wikipedia).';
CREATE TRIGGER person_link_audit BEFORE UPDATE ON person_link
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER person_link_own_entity BEFORE INSERT OR UPDATE ON person_link
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('person_link', 'state_code');
CREATE TRIGGER person_link_entity_types BEFORE INSERT OR UPDATE ON person_link
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('person_id', 'person');

-- person_match_input
CREATE TABLE person_match_input (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    person_id uuid,
    import_row_id uuid,
    affidavit_id uuid,
    relation_kind_code text NOT NULL,
    relative_name text NOT NULL,
    relative_name_normalised text NOT NULL,
    age_value smallint NOT NULL,
    age_as_of date NOT NULL,
    district_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    source_locator jsonb,
    CONSTRAINT person_match_input_pkey PRIMARY KEY (id),
    CONSTRAINT person_match_input_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT person_match_input_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT person_match_input_person_id_fkey FOREIGN KEY (person_id) REFERENCES entity(id),
    CONSTRAINT person_match_input_affidavit_id_fkey FOREIGN KEY (affidavit_id) REFERENCES entity(id),
    CONSTRAINT person_match_input_district_id_fkey FOREIGN KEY (district_id) REFERENCES entity(id),
    CONSTRAINT person_match_input_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT person_match_input_key UNIQUE (import_row_id, relation_kind_code),
    CONSTRAINT person_match_input_relation_kind_code_check CHECK (relation_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT person_match_input_age_value_check CHECK (age_value BETWEEN 0 AND 130)
);
COMMENT ON TABLE person_match_input IS 'Private. Matching input (relative''s name, age) read only by the importer. Never copied into the public record.';
CREATE INDEX person_match_input_person_id_idx ON person_match_input (person_id);
CREATE INDEX person_match_input_affidavit_id_idx ON person_match_input (affidavit_id);
CREATE INDEX person_match_input_district_id_idx ON person_match_input (district_id);
CREATE INDEX person_match_input_source_record_id_idx ON person_match_input (source_record_id);
CREATE INDEX person_match_input_name_trgm_idx ON person_match_input USING gin (relative_name_normalised gin_trgm_ops);
CREATE TRIGGER person_match_input_audit BEFORE UPDATE ON person_match_input
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER person_match_input_entity_types BEFORE INSERT OR UPDATE ON person_match_input
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('person_id', 'person', 'affidavit_id', 'affidavit', 'district_id', 'district', 'source_record_id', 'source_record');

-- post
CREATE TABLE post (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    place_id uuid NOT NULL,
    role_code text NOT NULL,
    post_key text DEFAULT '' NOT NULL,
    CONSTRAINT post_pkey PRIMARY KEY (id),
    CONSTRAINT post_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT post_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT post_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT post_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT post_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT post_key UNIQUE (state_code, place_id, role_code, post_key),
    CONSTRAINT post_role_code_check CHECK (role_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE post IS 'An enduring role for a place, such as the MLA post of a seat or one ministry.';
CREATE TRIGGER post_audit BEFORE UPDATE ON post
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER post_own_entity BEFORE INSERT OR UPDATE ON post
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('post', 'state_code');
CREATE TRIGGER post_entity_types BEFORE INSERT OR UPDATE ON post
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('place_id', 'state,district,constituency,local_body,ward');

-- office_term
CREATE TABLE office_term (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    post_id uuid NOT NULL,
    person_id uuid NOT NULL,
    term_key text NOT NULL,
    CONSTRAINT office_term_pkey PRIMARY KEY (id),
    CONSTRAINT office_term_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT office_term_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT office_term_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT office_term_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT office_term_post_id_fkey FOREIGN KEY (post_id) REFERENCES entity(id),
    CONSTRAINT office_term_person_id_fkey FOREIGN KEY (person_id) REFERENCES entity(id),
    CONSTRAINT office_term_key UNIQUE (state_code, post_id, term_key)
);
COMMENT ON TABLE office_term IS 'One documented tenure of a person in a post.';
CREATE INDEX office_term_person_id_idx ON office_term (person_id);
CREATE TRIGGER office_term_audit BEFORE UPDATE ON office_term
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER office_term_own_entity BEFORE INSERT OR UPDATE ON office_term
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('office_term', 'state_code');
CREATE TRIGGER office_term_entity_types BEFORE INSERT OR UPDATE ON office_term
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('post_id', 'post', 'person_id', 'person');

-- legislature_term
CREATE TABLE legislature_term (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    body_code text NOT NULL,
    body_place_id uuid NOT NULL,
    term_key text NOT NULL,
    CONSTRAINT legislature_term_pkey PRIMARY KEY (id),
    CONSTRAINT legislature_term_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT legislature_term_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT legislature_term_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT legislature_term_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT legislature_term_body_place_id_fkey FOREIGN KEY (body_place_id) REFERENCES entity(id),
    CONSTRAINT legislature_term_key UNIQUE (state_code, body_code, body_place_id, term_key),
    CONSTRAINT legislature_term_body_code_check CHECK (body_code IN ('lok_sabha', 'state_assembly', 'local_council'))
);
COMMENT ON TABLE legislature_term IS 'One term of an elected body: Lok Sabha, a state Assembly or a local council.';
CREATE INDEX legislature_term_body_place_id_idx ON legislature_term (body_place_id);
CREATE TRIGGER legislature_term_audit BEFORE UPDATE ON legislature_term
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER legislature_term_own_entity BEFORE INSERT OR UPDATE ON legislature_term
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('legislature_term', 'state_code');
CREATE TRIGGER legislature_term_entity_types BEFORE INSERT OR UPDATE ON legislature_term
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('body_place_id', 'state,local_body');

-- party
CREATE TABLE party (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    CONSTRAINT party_pkey PRIMARY KEY (id),
    CONSTRAINT party_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT party_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT party_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT party_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code)
);
COMMENT ON TABLE party IS 'Political party. National parties use the in routing key.';
CREATE TRIGGER party_audit BEFORE UPDATE ON party
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER party_own_entity BEFORE INSERT OR UPDATE ON party
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('party', 'state_code');

-- front
CREATE TABLE front (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    CONSTRAINT front_pkey PRIMARY KEY (id),
    CONSTRAINT front_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT front_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT front_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT front_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code)
);
COMMENT ON TABLE front IS 'Political alliance (front).';
CREATE TRIGGER front_audit BEFORE UPDATE ON front
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER front_own_entity BEFORE INSERT OR UPDATE ON front
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('front', 'state_code');

-- front_membership
CREATE TABLE front_membership (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    front_id uuid NOT NULL,
    party_id uuid NOT NULL,
    membership_key text NOT NULL,
    CONSTRAINT front_membership_pkey PRIMARY KEY (id),
    CONSTRAINT front_membership_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT front_membership_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT front_membership_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT front_membership_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT front_membership_front_id_fkey FOREIGN KEY (front_id) REFERENCES entity(id),
    CONSTRAINT front_membership_party_id_fkey FOREIGN KEY (party_id) REFERENCES entity(id),
    CONSTRAINT front_membership_key UNIQUE (state_code, front_id, party_id, membership_key)
);
COMMENT ON TABLE front_membership IS 'Dated membership of a party in a front.';
CREATE INDEX front_membership_party_id_idx ON front_membership (party_id);
CREATE TRIGGER front_membership_audit BEFORE UPDATE ON front_membership
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER front_membership_own_entity BEFORE INSERT OR UPDATE ON front_membership
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('front_membership', 'state_code');
CREATE TRIGGER front_membership_entity_types BEFORE INSERT OR UPDATE ON front_membership
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('front_id', 'front', 'party_id', 'party');

-- party_position
CREATE TABLE party_position (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    party_id uuid NOT NULL,
    person_id uuid NOT NULL,
    position_key text NOT NULL,
    CONSTRAINT party_position_pkey PRIMARY KEY (id),
    CONSTRAINT party_position_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT party_position_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT party_position_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT party_position_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT party_position_party_id_fkey FOREIGN KEY (party_id) REFERENCES entity(id),
    CONSTRAINT party_position_person_id_fkey FOREIGN KEY (person_id) REFERENCES entity(id),
    CONSTRAINT party_position_key UNIQUE (state_code, party_id, person_id, position_key)
);
COMMENT ON TABLE party_position IS 'Documented role inside a party. Never a government office.';
CREATE INDEX party_position_person_id_idx ON party_position (person_id);
CREATE TRIGGER party_position_audit BEFORE UPDATE ON party_position
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER party_position_own_entity BEFORE INSERT OR UPDATE ON party_position
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('party_position', 'state_code');
CREATE TRIGGER party_position_entity_types BEFORE INSERT OR UPDATE ON party_position
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('party_id', 'party', 'person_id', 'person');

-- person_current
CREATE TABLE person_current (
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
    name jsonb,
    slug text,
    gender_code text,
    photo_source_id uuid,
    biography jsonb,
    birth_place jsonb,
    native_place jsonb,
    nationality_code text,
    languages_known text[],
    links jsonb,
    CONSTRAINT person_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT person_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT person_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT person_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT person_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT person_current_photo_source_id_fkey FOREIGN KEY (photo_source_id) REFERENCES entity(id),
    CONSTRAINT person_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT person_current_gender_code_check CHECK (gender_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT person_current_nationality_code_check CHECK (nationality_code ~ '^[A-Z]{2}$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE person_current IS 'Published projection: latest public version of each person.';
CREATE INDEX person_current_photo_source_id_idx ON person_current (photo_source_id);
CREATE INDEX person_current_public_id_idx ON person_current (public_id);
CREATE TRIGGER person_current_audit BEFORE UPDATE ON person_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- office_term_current
CREATE TABLE office_term_current (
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
    post_id uuid,
    person_id uuid,
    place_id uuid,
    party_id uuid,
    start_on date,
    end_on date,
    start_kind_code text,
    end_kind_code text,
    portfolio jsonb,
    legislature_term_id uuid,
    CONSTRAINT office_term_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT office_term_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT office_term_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT office_term_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT office_term_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT office_term_current_post_id_fkey FOREIGN KEY (post_id) REFERENCES entity(id),
    CONSTRAINT office_term_current_person_id_fkey FOREIGN KEY (person_id) REFERENCES entity(id),
    CONSTRAINT office_term_current_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT office_term_current_party_id_fkey FOREIGN KEY (party_id) REFERENCES entity(id),
    CONSTRAINT office_term_current_legislature_term_id_fkey FOREIGN KEY (legislature_term_id) REFERENCES entity(id),
    CONSTRAINT office_term_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT office_term_current_start_kind_code_check CHECK (start_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT office_term_current_end_kind_code_check CHECK (end_kind_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE office_term_current IS 'Published projection: office terms, including past terms.';
CREATE INDEX office_term_current_post_id_idx ON office_term_current (post_id);
CREATE INDEX office_term_current_person_id_idx ON office_term_current (person_id);
CREATE INDEX office_term_current_place_id_idx ON office_term_current (place_id);
CREATE INDEX office_term_current_party_id_idx ON office_term_current (party_id);
CREATE INDEX office_term_current_legislature_term_id_idx ON office_term_current (legislature_term_id);
CREATE INDEX office_term_current_public_id_idx ON office_term_current (public_id);
CREATE TRIGGER office_term_current_audit BEFORE UPDATE ON office_term_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- party_current
CREATE TABLE party_current (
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
    name jsonb,
    short_name jsonb,
    colour_hex text,
    recognition_code text,
    symbol jsonb,
    symbol_image_id uuid,
    slug text,
    CONSTRAINT party_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT party_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT party_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT party_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT party_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT party_current_symbol_image_id_fkey FOREIGN KEY (symbol_image_id) REFERENCES entity(id),
    CONSTRAINT party_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT party_current_colour_hex_check CHECK (colour_hex ~ '^#[0-9A-Fa-f]{6}$'),
    CONSTRAINT party_current_recognition_code_check CHECK (recognition_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE party_current IS 'Published projection: latest public version of each party.';
CREATE INDEX party_current_symbol_image_id_idx ON party_current (symbol_image_id);
CREATE INDEX party_current_public_id_idx ON party_current (public_id);
CREATE TRIGGER party_current_audit BEFORE UPDATE ON party_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- Partitions of the new partitioned tables for every state already registered.
SELECT pap_create_state_partition(state_code) FROM state ORDER BY state_code;
