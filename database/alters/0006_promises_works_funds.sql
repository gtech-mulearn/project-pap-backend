-- 0006: organisations, topics, manifestos, promises and evidence, fund schemes, works,
-- money events, fund positions, loans, and their projections.

-- topic
CREATE TABLE topic (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    code text NOT NULL,
    label jsonb NOT NULL,
    manifesto_project_code text,
    CONSTRAINT topic_pkey PRIMARY KEY (id),
    CONSTRAINT topic_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT topic_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT topic_code_key UNIQUE (code),
    CONSTRAINT topic_code_check CHECK (code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT topic_manifesto_project_code_check CHECK (manifesto_project_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE topic IS 'Controlled promise and work topic.';
CREATE TRIGGER topic_audit BEFORE UPDATE ON topic
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- organisation
CREATE TABLE organisation (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    org_kind_code text NOT NULL,
    CONSTRAINT organisation_pkey PRIMARY KEY (id),
    CONSTRAINT organisation_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT organisation_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT organisation_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT organisation_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT organisation_org_kind_code_check CHECK (org_kind_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE organisation IS 'Government department, agency, office, fund authority, lender or other body named in records.';
CREATE TRIGGER organisation_audit BEFORE UPDATE ON organisation
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER organisation_own_entity BEFORE INSERT OR UPDATE ON organisation
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('organisation', 'state_code');

-- topic_organisation
CREATE TABLE topic_organisation (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    topic_id uuid NOT NULL,
    organisation_id uuid NOT NULL,
    sort_order integer,
    CONSTRAINT topic_organisation_pkey PRIMARY KEY (id),
    CONSTRAINT topic_organisation_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT topic_organisation_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT topic_organisation_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT topic_organisation_topic_id_fkey FOREIGN KEY (topic_id) REFERENCES topic(id),
    CONSTRAINT topic_organisation_organisation_id_fkey FOREIGN KEY (organisation_id) REFERENCES entity(id),
    CONSTRAINT topic_organisation_key UNIQUE (state_code, topic_id, organisation_id)
);
COMMENT ON TABLE topic_organisation IS 'Editorial state-pack label for topic cards. Never a fact or an input to a status or total.';
CREATE INDEX topic_organisation_organisation_id_idx ON topic_organisation (organisation_id);
CREATE TRIGGER topic_organisation_audit BEFORE UPDATE ON topic_organisation
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER topic_organisation_entity_types BEFORE INSERT OR UPDATE ON topic_organisation
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('organisation_id', 'organisation');

-- manifesto
CREATE TABLE manifesto (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    election_id uuid NOT NULL,
    issuer_id uuid NOT NULL,
    scope_place_id uuid,
    manifesto_key text NOT NULL,
    CONSTRAINT manifesto_pkey PRIMARY KEY (id),
    CONSTRAINT manifesto_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT manifesto_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT manifesto_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT manifesto_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT manifesto_election_id_fkey FOREIGN KEY (election_id) REFERENCES entity(id),
    CONSTRAINT manifesto_issuer_id_fkey FOREIGN KEY (issuer_id) REFERENCES entity(id),
    CONSTRAINT manifesto_scope_place_id_fkey FOREIGN KEY (scope_place_id) REFERENCES entity(id),
    CONSTRAINT manifesto_key UNIQUE NULLS NOT DISTINCT (state_code, issuer_id, election_id, scope_place_id, manifesto_key)
);
COMMENT ON TABLE manifesto IS 'One manifesto across its language editions.';
CREATE INDEX manifesto_election_id_idx ON manifesto (election_id);
CREATE INDEX manifesto_scope_place_id_idx ON manifesto (scope_place_id);
CREATE TRIGGER manifesto_audit BEFORE UPDATE ON manifesto
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER manifesto_own_entity BEFORE INSERT OR UPDATE ON manifesto
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('manifesto', 'state_code');
CREATE TRIGGER manifesto_entity_types BEFORE INSERT OR UPDATE ON manifesto
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('election_id', 'election', 'issuer_id', 'party,front,person', 'scope_place_id', 'local_body,ward');

-- promise
CREATE TABLE promise (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    manifesto_id uuid NOT NULL,
    sequence_no integer NOT NULL,
    CONSTRAINT promise_pkey PRIMARY KEY (id),
    CONSTRAINT promise_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT promise_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT promise_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT promise_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT promise_manifesto_id_fkey FOREIGN KEY (manifesto_id) REFERENCES entity(id),
    CONSTRAINT promise_key UNIQUE (state_code, manifesto_id, sequence_no),
    CONSTRAINT promise_sequence_no_check CHECK (sequence_no > 0)
);
COMMENT ON TABLE promise IS 'One item extracted from a manifesto.';
CREATE TRIGGER promise_audit BEFORE UPDATE ON promise
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER promise_own_entity BEFORE INSERT OR UPDATE ON promise
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('promise', 'state_code');
CREATE TRIGGER promise_entity_types BEFORE INSERT OR UPDATE ON promise
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('manifesto_id', 'manifesto');

-- promise_place
CREATE TABLE promise_place (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    promise_id uuid NOT NULL,
    place_id uuid NOT NULL,
    CONSTRAINT promise_place_pkey PRIMARY KEY (id),
    CONSTRAINT promise_place_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT promise_place_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT promise_place_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT promise_place_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT promise_place_promise_id_fkey FOREIGN KEY (promise_id) REFERENCES entity(id),
    CONSTRAINT promise_place_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT promise_place_key UNIQUE (state_code, promise_id, place_id)
);
COMMENT ON TABLE promise_place IS 'Documented place a promise covers.';
CREATE INDEX promise_place_place_id_idx ON promise_place (place_id);
CREATE TRIGGER promise_place_audit BEFORE UPDATE ON promise_place
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER promise_place_own_entity BEFORE INSERT OR UPDATE ON promise_place
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('promise_place', 'state_code');
CREATE TRIGGER promise_place_entity_types BEFORE INSERT OR UPDATE ON promise_place
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('promise_id', 'promise', 'place_id', 'state,district,constituency,local_body,ward');

-- evidence_link
CREATE TABLE evidence_link (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    promise_id uuid NOT NULL,
    work_id uuid,
    evidence_source_id uuid NOT NULL,
    evidence_key text NOT NULL,
    CONSTRAINT evidence_link_pkey PRIMARY KEY (id),
    CONSTRAINT evidence_link_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT evidence_link_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT evidence_link_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT evidence_link_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT evidence_link_promise_id_fkey FOREIGN KEY (promise_id) REFERENCES entity(id),
    CONSTRAINT evidence_link_work_id_fkey FOREIGN KEY (work_id) REFERENCES entity(id),
    CONSTRAINT evidence_link_evidence_source_id_fkey FOREIGN KEY (evidence_source_id) REFERENCES entity(id),
    CONSTRAINT evidence_link_key UNIQUE (state_code, promise_id, evidence_key)
);
COMMENT ON TABLE evidence_link IS 'Dated, documented connection between a promise and a work or other record.';
CREATE INDEX evidence_link_work_id_idx ON evidence_link (work_id);
CREATE INDEX evidence_link_evidence_source_id_idx ON evidence_link (evidence_source_id);
CREATE TRIGGER evidence_link_audit BEFORE UPDATE ON evidence_link
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER evidence_link_own_entity BEFORE INSERT OR UPDATE ON evidence_link
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('evidence_link', 'state_code');
CREATE TRIGGER evidence_link_entity_types BEFORE INSERT OR UPDATE ON evidence_link
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('promise_id', 'promise', 'work_id', 'work', 'evidence_source_id', 'source_record');

-- government_claim
CREATE TABLE government_claim (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    source_record_id uuid NOT NULL,
    subject_id uuid NOT NULL,
    statement_key text NOT NULL,
    CONSTRAINT government_claim_pkey PRIMARY KEY (id),
    CONSTRAINT government_claim_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT government_claim_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT government_claim_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT government_claim_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT government_claim_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT government_claim_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES entity(id),
    CONSTRAINT government_claim_key UNIQUE (state_code, source_record_id, subject_id, statement_key)
);
COMMENT ON TABLE government_claim IS 'Attributed government statement about progress. Shown beside documented status, never merged.';
CREATE INDEX government_claim_subject_id_idx ON government_claim (subject_id);
CREATE TRIGGER government_claim_audit BEFORE UPDATE ON government_claim
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER government_claim_own_entity BEFORE INSERT OR UPDATE ON government_claim
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('government_claim', 'state_code');
CREATE TRIGGER government_claim_entity_types BEFORE INSERT OR UPDATE ON government_claim
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record', 'subject_id', 'promise,work,state,district,constituency,local_body,ward');

-- organisation_current
CREATE TABLE organisation_current (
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
    org_kind_code text,
    name jsonb,
    short_name jsonb,
    parent_org_id uuid,
    government_level_code text,
    slug text,
    CONSTRAINT organisation_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT organisation_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT organisation_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT organisation_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT organisation_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT organisation_current_parent_org_id_fkey FOREIGN KEY (parent_org_id) REFERENCES entity(id),
    CONSTRAINT organisation_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT organisation_current_org_kind_code_check CHECK (org_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT organisation_current_government_level_code_check CHECK (government_level_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE organisation_current IS 'Published projection: organisations (department pages).';
CREATE INDEX organisation_current_parent_org_id_idx ON organisation_current (parent_org_id);
CREATE INDEX organisation_current_public_id_idx ON organisation_current (public_id);
CREATE TRIGGER organisation_current_audit BEFORE UPDATE ON organisation_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- promise_current
CREATE TABLE promise_current (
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
    manifesto_id uuid,
    promise_text jsonb,
    topic_code text,
    department_id uuid,
    target_quantity numeric,
    target_unit_code text,
    due_on date,
    CONSTRAINT promise_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT promise_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT promise_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT promise_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT promise_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT promise_current_manifesto_id_fkey FOREIGN KEY (manifesto_id) REFERENCES entity(id),
    CONSTRAINT promise_current_department_id_fkey FOREIGN KEY (department_id) REFERENCES entity(id),
    CONSTRAINT promise_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT promise_current_topic_code_check CHECK (topic_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT promise_current_target_unit_code_check CHECK (target_unit_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE promise_current IS 'Published projection: promises. Status comes from the promise_status view.';
CREATE INDEX promise_current_manifesto_id_idx ON promise_current (manifesto_id);
CREATE INDEX promise_current_department_id_idx ON promise_current (department_id);
CREATE INDEX promise_current_public_id_idx ON promise_current (public_id);
CREATE TRIGGER promise_current_audit BEFORE UPDATE ON promise_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- fund_scheme
CREATE TABLE fund_scheme (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    scheme_code text NOT NULL,
    CONSTRAINT fund_scheme_pkey PRIMARY KEY (id),
    CONSTRAINT fund_scheme_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT fund_scheme_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT fund_scheme_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT fund_scheme_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT fund_scheme_key UNIQUE (state_code, scheme_code),
    CONSTRAINT fund_scheme_scheme_code_check CHECK (scheme_code ~ '^[a-z0-9][a-z0-9_.-]*$')
);
COMMENT ON TABLE fund_scheme IS 'One funding programme.';
CREATE TRIGGER fund_scheme_audit BEFORE UPDATE ON fund_scheme
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER fund_scheme_own_entity BEFORE INSERT OR UPDATE ON fund_scheme
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('fund_scheme', 'state_code');

-- fund_scheme_current
CREATE TABLE fund_scheme_current (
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
    scheme_code text,
    name jsonb,
    short_name jsonb,
    fund_group_code text,
    administering_org_id uuid,
    government_level_code text,
    rules_source_id uuid,
    CONSTRAINT fund_scheme_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT fund_scheme_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT fund_scheme_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT fund_scheme_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT fund_scheme_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT fund_scheme_current_administering_org_id_fkey FOREIGN KEY (administering_org_id) REFERENCES entity(id),
    CONSTRAINT fund_scheme_current_rules_source_id_fkey FOREIGN KEY (rules_source_id) REFERENCES entity(id),
    CONSTRAINT fund_scheme_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT fund_scheme_current_scheme_code_check CHECK (scheme_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT fund_scheme_current_fund_group_code_check CHECK (fund_group_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT fund_scheme_current_government_level_code_check CHECK (government_level_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE fund_scheme_current IS 'Published projection: fund schemes (fund pages).';
CREATE INDEX fund_scheme_current_administering_org_id_idx ON fund_scheme_current (administering_org_id);
CREATE INDEX fund_scheme_current_rules_source_id_idx ON fund_scheme_current (rules_source_id);
CREATE INDEX fund_scheme_current_public_id_idx ON fund_scheme_current (public_id);
CREATE TRIGGER fund_scheme_current_audit BEFORE UPDATE ON fund_scheme_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- work
CREATE TABLE work (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    CONSTRAINT work_pkey PRIMARY KEY (id),
    CONSTRAINT work_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT work_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT work_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT work_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code)
);
COMMENT ON TABLE work IS 'One public project across source systems. Its national ID is the OC4IDS project ID.';
CREATE TRIGGER work_audit BEFORE UPDATE ON work
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER work_own_entity BEFORE INSERT OR UPDATE ON work
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('work', 'state_code');

-- work_place
CREATE TABLE work_place (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    work_id uuid NOT NULL,
    place_id uuid NOT NULL,
    CONSTRAINT work_place_pkey PRIMARY KEY (id),
    CONSTRAINT work_place_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT work_place_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT work_place_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT work_place_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT work_place_work_id_fkey FOREIGN KEY (work_id) REFERENCES entity(id),
    CONSTRAINT work_place_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT work_place_key UNIQUE (state_code, work_id, place_id)
);
COMMENT ON TABLE work_place IS 'Documented location link for a work.';
CREATE INDEX work_place_place_id_idx ON work_place (place_id);
CREATE TRIGGER work_place_audit BEFORE UPDATE ON work_place
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER work_place_own_entity BEFORE INSERT OR UPDATE ON work_place
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('work_place', 'state_code');
CREATE TRIGGER work_place_entity_types BEFORE INSERT OR UPDATE ON work_place
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('work_id', 'work', 'place_id', 'state,district,constituency,local_body,ward');

-- money_event
CREATE TABLE money_event (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    work_id uuid NOT NULL,
    event_key text NOT NULL,
    CONSTRAINT money_event_pkey PRIMARY KEY (id),
    CONSTRAINT money_event_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT money_event_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT money_event_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT money_event_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT money_event_work_id_fkey FOREIGN KEY (work_id) REFERENCES entity(id),
    CONSTRAINT money_event_key UNIQUE (state_code, work_id, event_key)
);
COMMENT ON TABLE money_event IS 'One official order, transaction or certificate on a work''s timeline.';
CREATE TRIGGER money_event_audit BEFORE UPDATE ON money_event
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER money_event_own_entity BEFORE INSERT OR UPDATE ON money_event
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('money_event', 'state_code');
CREATE TRIGGER money_event_entity_types BEFORE INSERT OR UPDATE ON money_event
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('work_id', 'work');

-- work_current
CREATE TABLE work_current (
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
    title jsonb,
    category_code text,
    scheme_id uuid,
    department_id uuid,
    implementing_org_id uuid,
    implementing_office_name jsonb,
    proposed_by_person_id uuid,
    planned_start_on date,
    due_on date,
    is_multi_seat boolean,
    project_reference text,
    location_description jsonb,
    sanction_financial_year_start smallint,
    CONSTRAINT work_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT work_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT work_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT work_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT work_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT work_current_scheme_id_fkey FOREIGN KEY (scheme_id) REFERENCES entity(id),
    CONSTRAINT work_current_department_id_fkey FOREIGN KEY (department_id) REFERENCES entity(id),
    CONSTRAINT work_current_implementing_org_id_fkey FOREIGN KEY (implementing_org_id) REFERENCES entity(id),
    CONSTRAINT work_current_proposed_by_person_id_fkey FOREIGN KEY (proposed_by_person_id) REFERENCES entity(id),
    CONSTRAINT work_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT work_current_category_code_check CHECK (category_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE work_current IS 'Published projection: works. Status and per-seat figures come from views.';
CREATE INDEX work_current_scheme_id_idx ON work_current (scheme_id);
CREATE INDEX work_current_department_id_idx ON work_current (department_id);
CREATE INDEX work_current_implementing_org_id_idx ON work_current (implementing_org_id);
CREATE INDEX work_current_proposed_by_person_id_idx ON work_current (proposed_by_person_id);
CREATE INDEX work_current_public_id_idx ON work_current (public_id);
CREATE TRIGGER work_current_audit BEFORE UPDATE ON work_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- fund_position
CREATE TABLE fund_position (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    scheme_id uuid NOT NULL,
    recipient_id uuid NOT NULL,
    financial_year_start smallint NOT NULL,
    statement_as_of date NOT NULL,
    statement_key text NOT NULL,
    CONSTRAINT fund_position_pkey PRIMARY KEY (id),
    CONSTRAINT fund_position_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT fund_position_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT fund_position_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT fund_position_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT fund_position_scheme_id_fkey FOREIGN KEY (scheme_id) REFERENCES entity(id),
    CONSTRAINT fund_position_recipient_id_fkey FOREIGN KEY (recipient_id) REFERENCES entity(id),
    CONSTRAINT fund_position_key UNIQUE (state_code, scheme_id, recipient_id, financial_year_start, statement_as_of, statement_key),
    CONSTRAINT fund_position_financial_year_start_check CHECK (financial_year_start BETWEEN 1950 AND 2100)
);
COMMENT ON TABLE fund_position IS 'One as-of statement for a scheme, recipient and financial year.';
CREATE INDEX fund_position_recipient_id_idx ON fund_position (recipient_id);
CREATE TRIGGER fund_position_audit BEFORE UPDATE ON fund_position
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER fund_position_own_entity BEFORE INSERT OR UPDATE ON fund_position
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('fund_position', 'state_code');
CREATE TRIGGER fund_position_entity_types BEFORE INSERT OR UPDATE ON fund_position
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('scheme_id', 'fund_scheme', 'recipient_id', 'state,district,constituency,local_body,ward,person');

-- fund_position_current
CREATE TABLE fund_position_current (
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
    scheme_id uuid,
    recipient_id uuid,
    financial_year_start smallint,
    statement_as_of date,
    statement_key text,
    currency_code char(3),
    allocated_paise bigint,
    sanctioned_paise bigint,
    released_paise bigint,
    spent_paise bigint,
    CONSTRAINT fund_position_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT fund_position_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT fund_position_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT fund_position_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT fund_position_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT fund_position_current_scheme_id_fkey FOREIGN KEY (scheme_id) REFERENCES entity(id),
    CONSTRAINT fund_position_current_recipient_id_fkey FOREIGN KEY (recipient_id) REFERENCES entity(id),
    CONSTRAINT fund_position_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT fund_position_current_currency_code_check CHECK (currency_code ~ '^[A-Z]{3}$'),
    CONSTRAINT fund_position_current_allocated_paise_check CHECK (allocated_paise >= 0),
    CONSTRAINT fund_position_current_sanctioned_paise_check CHECK (sanctioned_paise >= 0),
    CONSTRAINT fund_position_current_released_paise_check CHECK (released_paise >= 0),
    CONSTRAINT fund_position_current_spent_paise_check CHECK (spent_paise >= 0)
) PARTITION BY LIST (state_code);
COMMENT ON TABLE fund_position_current IS 'Published projection: fund statements.';
CREATE INDEX fund_position_current_scheme_id_idx ON fund_position_current (scheme_id);
CREATE INDEX fund_position_current_recipient_id_idx ON fund_position_current (recipient_id);
CREATE INDEX fund_position_current_public_id_idx ON fund_position_current (public_id);
CREATE TRIGGER fund_position_current_audit BEFORE UPDATE ON fund_position_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- loan
CREATE TABLE loan (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    borrower_local_body_id uuid NOT NULL,
    loan_key text NOT NULL,
    CONSTRAINT loan_pkey PRIMARY KEY (id),
    CONSTRAINT loan_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT loan_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT loan_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT loan_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT loan_borrower_local_body_id_fkey FOREIGN KEY (borrower_local_body_id) REFERENCES entity(id),
    CONSTRAINT loan_key UNIQUE (state_code, borrower_local_body_id, loan_key)
);
COMMENT ON TABLE loan IS 'One public borrowing agreement of a local body.';
CREATE TRIGGER loan_audit BEFORE UPDATE ON loan
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER loan_own_entity BEFORE INSERT OR UPDATE ON loan
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('loan', 'state_code');
CREATE TRIGGER loan_entity_types BEFORE INSERT OR UPDATE ON loan
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('borrower_local_body_id', 'local_body');

-- loan_current
CREATE TABLE loan_current (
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
    borrower_local_body_id uuid,
    lender_name jsonb,
    lender_org_id uuid,
    agreement_reference text,
    purpose jsonb,
    currency_code char(3),
    sanctioned_paise bigint,
    outstanding_paise bigint,
    balance_as_of date,
    interest_rate_pct numeric,
    start_on date,
    end_on date,
    borrowed_paise bigint,
    last_repayment_year smallint,
    CONSTRAINT loan_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT loan_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT loan_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT loan_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT loan_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT loan_current_borrower_local_body_id_fkey FOREIGN KEY (borrower_local_body_id) REFERENCES entity(id),
    CONSTRAINT loan_current_lender_org_id_fkey FOREIGN KEY (lender_org_id) REFERENCES entity(id),
    CONSTRAINT loan_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT loan_current_currency_code_check CHECK (currency_code ~ '^[A-Z]{3}$'),
    CONSTRAINT loan_current_sanctioned_paise_check CHECK (sanctioned_paise >= 0),
    CONSTRAINT loan_current_outstanding_paise_check CHECK (outstanding_paise >= 0),
    CONSTRAINT loan_current_interest_rate_pct_check CHECK (interest_rate_pct >= 0),
    CONSTRAINT loan_current_borrowed_paise_check CHECK (borrowed_paise >= 0)
) PARTITION BY LIST (state_code);
COMMENT ON TABLE loan_current IS 'Published projection: loans.';
CREATE INDEX loan_current_borrower_local_body_id_idx ON loan_current (borrower_local_body_id);
CREATE INDEX loan_current_lender_org_id_idx ON loan_current (lender_org_id);
CREATE INDEX loan_current_public_id_idx ON loan_current (public_id);
CREATE TRIGGER loan_current_audit BEFORE UPDATE ON loan_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- Partitions of the new partitioned tables for every state already registered.
SELECT pap_create_state_partition(state_code) FROM state ORDER BY state_code;
