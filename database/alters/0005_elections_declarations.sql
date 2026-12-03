-- 0005: elections, contests, candidacies, affidavits and their lines, and projections.

-- election
CREATE TABLE election (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    authority_code text NOT NULL,
    election_type_code text NOT NULL,
    CONSTRAINT election_pkey PRIMARY KEY (id),
    CONSTRAINT election_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT election_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT election_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT election_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT election_authority_code_check CHECK (authority_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT election_election_type_code_check CHECK (election_type_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE election IS 'One election programme. Contests can be in several places.';
CREATE TRIGGER election_audit BEFORE UPDATE ON election
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER election_own_entity BEFORE INSERT OR UPDATE ON election
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('election', 'state_code');

-- contest
CREATE TABLE contest (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    election_id uuid NOT NULL,
    seat_id uuid NOT NULL,
    CONSTRAINT contest_pkey PRIMARY KEY (id),
    CONSTRAINT contest_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT contest_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT contest_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT contest_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT contest_election_id_fkey FOREIGN KEY (election_id) REFERENCES entity(id),
    CONSTRAINT contest_seat_id_fkey FOREIGN KEY (seat_id) REFERENCES entity(id),
    CONSTRAINT contest_key UNIQUE (state_code, election_id, seat_id)
);
COMMENT ON TABLE contest IS 'One seat in one election.';
CREATE INDEX contest_seat_id_idx ON contest (seat_id);
CREATE TRIGGER contest_audit BEFORE UPDATE ON contest
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER contest_own_entity BEFORE INSERT OR UPDATE ON contest
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('contest', 'state_code');
CREATE TRIGGER contest_entity_types BEFORE INSERT OR UPDATE ON contest
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('election_id', 'election', 'seat_id', 'constituency,ward');

-- candidacy
CREATE TABLE candidacy (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    contest_id uuid NOT NULL,
    person_id uuid NOT NULL,
    CONSTRAINT candidacy_pkey PRIMARY KEY (id),
    CONSTRAINT candidacy_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT candidacy_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT candidacy_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT candidacy_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT candidacy_contest_id_fkey FOREIGN KEY (contest_id) REFERENCES entity(id),
    CONSTRAINT candidacy_person_id_fkey FOREIGN KEY (person_id) REFERENCES entity(id),
    CONSTRAINT candidacy_key UNIQUE (state_code, contest_id, person_id)
);
COMMENT ON TABLE candidacy IS 'One matched candidate entry in a contest.';
CREATE INDEX candidacy_person_id_idx ON candidacy (person_id);
CREATE TRIGGER candidacy_audit BEFORE UPDATE ON candidacy
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER candidacy_own_entity BEFORE INSERT OR UPDATE ON candidacy
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('candidacy', 'state_code');
CREATE TRIGGER candidacy_entity_types BEFORE INSERT OR UPDATE ON candidacy
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('contest_id', 'contest', 'person_id', 'person');

-- affidavit
CREATE TABLE affidavit (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    candidacy_id uuid NOT NULL,
    filing_key text NOT NULL,
    CONSTRAINT affidavit_pkey PRIMARY KEY (id),
    CONSTRAINT affidavit_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT affidavit_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT affidavit_candidacy_id_fkey FOREIGN KEY (candidacy_id) REFERENCES entity(id),
    CONSTRAINT affidavit_key UNIQUE (state_code, candidacy_id, filing_key)
);
COMMENT ON TABLE affidavit IS 'One official declaration filing for a candidacy.';
CREATE TRIGGER affidavit_audit BEFORE UPDATE ON affidavit
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER affidavit_own_entity BEFORE INSERT OR UPDATE ON affidavit
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('affidavit', 'state_code');
CREATE TRIGGER affidavit_entity_types BEFORE INSERT OR UPDATE ON affidavit
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('candidacy_id', 'candidacy');

-- affidavit_education
CREATE TABLE affidavit_education (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    affidavit_id uuid NOT NULL,
    line_key text NOT NULL,
    CONSTRAINT affidavit_education_pkey PRIMARY KEY (id),
    CONSTRAINT affidavit_education_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT affidavit_education_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_education_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_education_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT affidavit_education_affidavit_id_fkey FOREIGN KEY (affidavit_id) REFERENCES entity(id),
    CONSTRAINT affidavit_education_key UNIQUE (state_code, affidavit_id, line_key)
);
COMMENT ON TABLE affidavit_education IS 'One education line in a filing.';
CREATE TRIGGER affidavit_education_audit BEFORE UPDATE ON affidavit_education
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER affidavit_education_own_entity BEFORE INSERT OR UPDATE ON affidavit_education
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('affidavit_education', 'state_code');
CREATE TRIGGER affidavit_education_entity_types BEFORE INSERT OR UPDATE ON affidavit_education
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('affidavit_id', 'affidavit');

-- affidavit_asset
CREATE TABLE affidavit_asset (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    affidavit_id uuid NOT NULL,
    line_key text NOT NULL,
    CONSTRAINT affidavit_asset_pkey PRIMARY KEY (id),
    CONSTRAINT affidavit_asset_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT affidavit_asset_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_asset_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_asset_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT affidavit_asset_affidavit_id_fkey FOREIGN KEY (affidavit_id) REFERENCES entity(id),
    CONSTRAINT affidavit_asset_key UNIQUE (state_code, affidavit_id, line_key)
);
COMMENT ON TABLE affidavit_asset IS 'One declared asset line in a filing.';
CREATE TRIGGER affidavit_asset_audit BEFORE UPDATE ON affidavit_asset
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER affidavit_asset_own_entity BEFORE INSERT OR UPDATE ON affidavit_asset
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('affidavit_asset', 'state_code');
CREATE TRIGGER affidavit_asset_entity_types BEFORE INSERT OR UPDATE ON affidavit_asset
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('affidavit_id', 'affidavit');

-- affidavit_liability
CREATE TABLE affidavit_liability (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    affidavit_id uuid NOT NULL,
    line_key text NOT NULL,
    CONSTRAINT affidavit_liability_pkey PRIMARY KEY (id),
    CONSTRAINT affidavit_liability_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT affidavit_liability_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_liability_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_liability_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT affidavit_liability_affidavit_id_fkey FOREIGN KEY (affidavit_id) REFERENCES entity(id),
    CONSTRAINT affidavit_liability_key UNIQUE (state_code, affidavit_id, line_key)
);
COMMENT ON TABLE affidavit_liability IS 'One declared liability line in a filing.';
CREATE TRIGGER affidavit_liability_audit BEFORE UPDATE ON affidavit_liability
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER affidavit_liability_own_entity BEFORE INSERT OR UPDATE ON affidavit_liability
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('affidavit_liability', 'state_code');
CREATE TRIGGER affidavit_liability_entity_types BEFORE INSERT OR UPDATE ON affidavit_liability
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('affidavit_id', 'affidavit');

-- affidavit_case
CREATE TABLE affidavit_case (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    affidavit_id uuid NOT NULL,
    line_key text NOT NULL,
    CONSTRAINT affidavit_case_pkey PRIMARY KEY (id),
    CONSTRAINT affidavit_case_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT affidavit_case_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_case_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_case_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT affidavit_case_affidavit_id_fkey FOREIGN KEY (affidavit_id) REFERENCES entity(id),
    CONSTRAINT affidavit_case_key UNIQUE (state_code, affidavit_id, line_key)
);
COMMENT ON TABLE affidavit_case IS 'One case as declared in a filing.';
CREATE TRIGGER affidavit_case_audit BEFORE UPDATE ON affidavit_case
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER affidavit_case_own_entity BEFORE INSERT OR UPDATE ON affidavit_case
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('affidavit_case', 'state_code');
CREATE TRIGGER affidavit_case_entity_types BEFORE INSERT OR UPDATE ON affidavit_case
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('affidavit_id', 'affidavit');

-- election_current
CREATE TABLE election_current (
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
    authority_code text,
    election_type_code text,
    election_year smallint,
    poll_from date,
    poll_to date,
    count_on date,
    CONSTRAINT election_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT election_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT election_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT election_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT election_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT election_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT election_current_authority_code_check CHECK (authority_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT election_current_election_type_code_check CHECK (election_type_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE election_current IS 'Published projection: elections.';
CREATE INDEX election_current_public_id_idx ON election_current (public_id);
CREATE TRIGGER election_current_audit BEFORE UPDATE ON election_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- affidavit_current
CREATE TABLE affidavit_current (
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
    candidacy_id uuid,
    filed_on date,
    source_record_id uuid,
    age_at_filing smallint,
    occupation jsonb,
    name_in_affidavit text,
    father_name jsonb,
    mother_name jsonb,
    declared_case_count integer,
    declared_conviction_count integer,
    CONSTRAINT affidavit_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT affidavit_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT affidavit_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT affidavit_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT affidavit_current_candidacy_id_fkey FOREIGN KEY (candidacy_id) REFERENCES entity(id),
    CONSTRAINT affidavit_current_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT affidavit_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT affidavit_current_declared_case_count_check CHECK (declared_case_count >= 0),
    CONSTRAINT affidavit_current_declared_conviction_count_check CHECK (declared_conviction_count >= 0)
) PARTITION BY LIST (state_code);
COMMENT ON TABLE affidavit_current IS 'Published projection: affidavits. Detail lines join by affidavit ID.';
CREATE INDEX affidavit_current_candidacy_id_idx ON affidavit_current (candidacy_id);
CREATE INDEX affidavit_current_source_record_id_idx ON affidavit_current (source_record_id);
CREATE INDEX affidavit_current_public_id_idx ON affidavit_current (public_id);
CREATE TRIGGER affidavit_current_audit BEFORE UPDATE ON affidavit_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- Partitions of the new partitioned tables for every state already registered.
SELECT pap_create_state_partition(state_code) FROM state ORDER BY state_code;
