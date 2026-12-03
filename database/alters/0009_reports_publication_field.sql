-- 0009: reports and correction notes, RTI, coverage, dead letters, contribution credit, search
-- aliases, the publish outbox, data releases, field observations and council records.
-- citizen_rating (Phase 2) is not created: its layout awaits the feedback decision.
-- The reply email on reports is not created: it awaits the reply-email decision.

-- report
CREATE TABLE report (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    submission_key uuid NOT NULL,
    public_reference text NOT NULL,
    report_type_code text NOT NULL,
    issue_kind_code text,
    page_path text,
    suggested_url text,
    target_entity_id uuid,
    target_claim_state_code text,
    target_claim_id uuid,
    scope_place_id uuid,
    description jsonb NOT NULL,
    workflow_state_code text NOT NULL,
    resolution_code text,
    closed_at timestamptz,
    CONSTRAINT report_pkey PRIMARY KEY (id),
    CONSTRAINT report_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT report_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT report_target_entity_id_fkey FOREIGN KEY (target_entity_id) REFERENCES entity(id),
    CONSTRAINT report_scope_place_id_fkey FOREIGN KEY (scope_place_id) REFERENCES entity(id),
    CONSTRAINT report_submission_key_key UNIQUE (submission_key),
    CONSTRAINT report_public_reference_key UNIQUE (public_reference),
    CONSTRAINT report_public_reference_check CHECK (public_reference ~ '^RPT-[0-9]{4}-[0-9]{4,}$'),
    CONSTRAINT report_report_type_code_check CHECK (report_type_code IN ('correction', 'missing_source', 'record_submission', 'right_of_reply')),
    CONSTRAINT report_issue_kind_code_check CHECK (issue_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT report_page_path_check CHECK (page_path ~ '^/[^?#]*$'),
    CONSTRAINT report_workflow_state_code_check CHECK (workflow_state_code IN ('received', 'checked', 'closed')),
    CONSTRAINT report_resolution_code_check CHECK (resolution_code IN ('corrected', 'explained')),
    CONSTRAINT report_check1 CHECK ((target_claim_id IS NULL) = (target_claim_state_code IS NULL)),
    CONSTRAINT report_check2 CHECK ((workflow_state_code = 'closed') = (closed_at IS NOT NULL AND resolution_code IS NOT NULL)),
    CONSTRAINT report_target_claim_fkey FOREIGN KEY (target_claim_id, target_claim_state_code) REFERENCES claim(id, state_code)
);
COMMENT ON TABLE report IS 'Private intake for a correction, missing document, record submission or right of reply. No reporter contact details.';
CREATE INDEX report_target_entity_id_idx ON report (target_entity_id);
CREATE INDEX report_scope_place_id_idx ON report (scope_place_id);
CREATE INDEX report_target_claim_id_idx ON report (target_claim_id);
CREATE INDEX report_open_idx ON report (workflow_state_code, created_at);
CREATE TRIGGER report_audit BEFORE UPDATE ON report
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- report_source
CREATE TABLE report_source (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    report_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    source_locators jsonb,
    CONSTRAINT report_source_pkey PRIMARY KEY (id),
    CONSTRAINT report_source_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT report_source_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT report_source_report_id_fkey FOREIGN KEY (report_id) REFERENCES report(id),
    CONSTRAINT report_source_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT report_source_key UNIQUE (report_id, source_record_id)
);
COMMENT ON TABLE report_source IS 'Document submitted with a report.';
CREATE INDEX report_source_source_record_id_idx ON report_source (source_record_id);
CREATE TRIGGER report_source_audit BEFORE UPDATE ON report_source
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER report_source_entity_types BEFORE INSERT OR UPDATE ON report_source
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- correction_note
CREATE TABLE correction_note (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    entity_id uuid NOT NULL,
    report_id uuid,
    claim_event_state_code text,
    claim_event_id uuid,
    resolution_code text NOT NULL,
    note_on date NOT NULL,
    note_text jsonb NOT NULL,
    note_key text NOT NULL,
    CONSTRAINT correction_note_pkey PRIMARY KEY (id),
    CONSTRAINT correction_note_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT correction_note_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT correction_note_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT correction_note_report_id_fkey FOREIGN KEY (report_id) REFERENCES report(id),
    CONSTRAINT correction_note_note_key_key UNIQUE (note_key),
    CONSTRAINT correction_note_resolution_code_check CHECK (resolution_code IN ('corrected', 'explained')),
    CONSTRAINT correction_note_check1 CHECK ((claim_event_id IS NULL) = (claim_event_state_code IS NULL)),
    CONSTRAINT correction_note_check2 CHECK (resolution_code <> 'corrected' OR claim_event_id IS NOT NULL),
    CONSTRAINT correction_note_claim_event_fkey FOREIGN KEY (claim_event_id, claim_event_state_code) REFERENCES claim_event(id, state_code)
);
COMMENT ON TABLE correction_note IS 'Public, append-only dated note on a page saying what was corrected or why nothing changed.';
CREATE INDEX correction_note_entity_id_idx ON correction_note (entity_id);
CREATE INDEX correction_note_report_id_idx ON correction_note (report_id);
CREATE INDEX correction_note_claim_event_id_idx ON correction_note (claim_event_id);
CREATE TRIGGER correction_note_append_only BEFORE UPDATE OR DELETE ON correction_note
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- rti_request
CREATE TABLE rti_request (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    target_entity_id uuid NOT NULL,
    dataset_code text,
    request_reference text,
    request_text jsonb NOT NULL,
    receiving_office_name jsonb NOT NULL,
    filed_on date,
    topic_code text NOT NULL,
    due_on date,
    appeal_filed_on date,
    workflow_state_code text NOT NULL,
    closed_at timestamptz,
    CONSTRAINT rti_request_pkey PRIMARY KEY (id),
    CONSTRAINT rti_request_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT rti_request_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT rti_request_target_entity_id_fkey FOREIGN KEY (target_entity_id) REFERENCES entity(id),
    CONSTRAINT rti_request_dataset_code_check CHECK (dataset_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT rti_request_topic_code_check CHECK (topic_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT rti_request_workflow_state_code_check CHECK (workflow_state_code IN ('prepared', 'filed', 'replied', 'closed'))
);
COMMENT ON TABLE rti_request IS 'Private register of RTI requests for missing official records.';
CREATE INDEX rti_request_target_entity_id_idx ON rti_request (target_entity_id);
CREATE TRIGGER rti_request_audit BEFORE UPDATE ON rti_request
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- rti_reply
CREATE TABLE rti_reply (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    rti_request_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    received_on date NOT NULL,
    CONSTRAINT rti_reply_pkey PRIMARY KEY (id),
    CONSTRAINT rti_reply_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT rti_reply_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT rti_reply_rti_request_id_fkey FOREIGN KEY (rti_request_id) REFERENCES rti_request(id),
    CONSTRAINT rti_reply_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT rti_reply_key UNIQUE (rti_request_id, source_record_id)
);
COMMENT ON TABLE rti_reply IS 'Official reply to an RTI request.';
CREATE INDEX rti_reply_source_record_id_idx ON rti_reply (source_record_id);
CREATE TRIGGER rti_reply_audit BEFORE UPDATE ON rti_reply
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER rti_reply_entity_types BEFORE INSERT OR UPDATE ON rti_reply
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- coverage_entry
CREATE TABLE coverage_entry (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    place_id uuid NOT NULL,
    dataset_code text NOT NULL,
    coverage_key text NOT NULL,
    coverage_state_code text NOT NULL,
    adapter_key text,
    source_record_id uuid,
    import_batch_id uuid,
    rti_request_id uuid,
    last_checked_at timestamptz NOT NULL,
    CONSTRAINT coverage_entry_pkey PRIMARY KEY (id),
    CONSTRAINT coverage_entry_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT coverage_entry_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT coverage_entry_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT coverage_entry_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT coverage_entry_import_batch_id_fkey FOREIGN KEY (import_batch_id) REFERENCES import_batch(id),
    CONSTRAINT coverage_entry_rti_request_id_fkey FOREIGN KEY (rti_request_id) REFERENCES rti_request(id),
    CONSTRAINT coverage_entry_key UNIQUE (place_id, dataset_code, coverage_key),
    CONSTRAINT coverage_entry_dataset_code_check CHECK (dataset_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT coverage_entry_coverage_state_code_check CHECK (coverage_state_code IN ('missing', 'requested', 'partial', 'available', 'not_added_yet', 'later_phase'))
);
COMMENT ON TABLE coverage_entry IS 'Coverage register: one dataset, place and period. Drives the not-added-yet and Requested by RTI states.';
CREATE INDEX coverage_entry_source_record_id_idx ON coverage_entry (source_record_id);
CREATE INDEX coverage_entry_import_batch_id_idx ON coverage_entry (import_batch_id);
CREATE INDEX coverage_entry_rti_request_id_idx ON coverage_entry (rti_request_id);
CREATE TRIGGER coverage_entry_audit BEFORE UPDATE ON coverage_entry
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER coverage_entry_entity_types BEFORE INSERT OR UPDATE ON coverage_entry
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- dead_letter
CREATE TABLE dead_letter (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    adapter_run_id uuid NOT NULL,
    input_key text NOT NULL,
    source_record_id uuid,
    staging_ref text,
    error_code text NOT NULL,
    error_details jsonb DEFAULT '{}'::jsonb NOT NULL,
    workflow_state_code text NOT NULL,
    replay_count integer DEFAULT 0 NOT NULL,
    replayed_by_run_id uuid,
    CONSTRAINT dead_letter_pkey PRIMARY KEY (id),
    CONSTRAINT dead_letter_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT dead_letter_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT dead_letter_adapter_run_id_fkey FOREIGN KEY (adapter_run_id) REFERENCES adapter_run(id),
    CONSTRAINT dead_letter_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT dead_letter_replayed_by_run_id_fkey FOREIGN KEY (replayed_by_run_id) REFERENCES adapter_run(id),
    CONSTRAINT dead_letter_key UNIQUE (adapter_run_id, input_key),
    CONSTRAINT dead_letter_error_code_check CHECK (error_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT dead_letter_workflow_state_code_check CHECK (workflow_state_code IN ('open', 'scheduled', 'resolved', 'discarded')),
    CONSTRAINT dead_letter_replay_count_check CHECK (replay_count >= 0)
);
COMMENT ON TABLE dead_letter IS 'Private failure queue for input that needs investigation before replay.';
CREATE INDEX dead_letter_source_record_id_idx ON dead_letter (source_record_id);
CREATE INDEX dead_letter_replayed_by_run_id_idx ON dead_letter (replayed_by_run_id);
CREATE TRIGGER dead_letter_audit BEFORE UPDATE ON dead_letter
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER dead_letter_entity_types BEFORE INSERT OR UPDATE ON dead_letter
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- contribution_event
CREATE TABLE contribution_event (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    event_key text NOT NULL,
    action_code text NOT NULL,
    contributor_user_id uuid,
    claim_event_state_code text,
    claim_event_id uuid,
    report_id uuid,
    import_batch_id uuid,
    CONSTRAINT contribution_event_pkey PRIMARY KEY (id),
    CONSTRAINT contribution_event_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT contribution_event_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT contribution_event_contributor_user_id_fkey FOREIGN KEY (contributor_user_id) REFERENCES "user"(id),
    CONSTRAINT contribution_event_report_id_fkey FOREIGN KEY (report_id) REFERENCES report(id),
    CONSTRAINT contribution_event_import_batch_id_fkey FOREIGN KEY (import_batch_id) REFERENCES import_batch(id),
    CONSTRAINT contribution_event_event_key_key UNIQUE (event_key),
    CONSTRAINT contribution_event_action_code_check CHECK (action_code IN ('collection', 'extraction', 'check', 'editorial', 'report')),
    CONSTRAINT contribution_event_check1 CHECK ((claim_event_id IS NULL) = (claim_event_state_code IS NULL)),
    CONSTRAINT contribution_event_check2 CHECK (num_nonnulls(claim_event_id, report_id, import_batch_id) >= 1),
    CONSTRAINT contribution_event_claim_event_fkey FOREIGN KEY (claim_event_id, claim_event_state_code) REFERENCES claim_event(id, state_code)
);
COMMENT ON TABLE contribution_event IS 'Append-only audit event that can supply approved public credit.';
CREATE INDEX contribution_event_contributor_user_id_idx ON contribution_event (contributor_user_id);
CREATE INDEX contribution_event_report_id_idx ON contribution_event (report_id);
CREATE INDEX contribution_event_import_batch_id_idx ON contribution_event (import_batch_id);
CREATE INDEX contribution_event_claim_event_id_idx ON contribution_event (claim_event_id);
CREATE TRIGGER contribution_event_append_only BEFORE UPDATE OR DELETE ON contribution_event
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- search_alias
CREATE TABLE search_alias (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    entity_id uuid NOT NULL,
    language_tag text NOT NULL,
    alias_kind_code text NOT NULL,
    alias_text text NOT NULL,
    normalized_text text NOT NULL,
    claim_state_code text NOT NULL,
    claim_id uuid NOT NULL,
    CONSTRAINT search_alias_pkey PRIMARY KEY (id),
    CONSTRAINT search_alias_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT search_alias_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT search_alias_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT search_alias_key UNIQUE (entity_id, language_tag, alias_kind_code, normalized_text),
    CONSTRAINT search_alias_language_tag_check CHECK (language_tag ~ '^[a-z]{2,3}(-[A-Za-z0-9]+)*$'),
    CONSTRAINT search_alias_alias_kind_code_check CHECK (alias_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT search_alias_claim_fkey FOREIGN KEY (claim_id, claim_state_code) REFERENCES claim(id, state_code)
);
COMMENT ON TABLE search_alias IS 'Rebuildable search input: one text variant in one language or script for a public record.';
CREATE INDEX search_alias_claim_id_idx ON search_alias (claim_id);
CREATE INDEX search_alias_trgm_idx ON search_alias USING gin (normalized_text gin_trgm_ops);
CREATE TRIGGER search_alias_audit BEFORE UPDATE ON search_alias
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- publish_outbox
CREATE TABLE publish_outbox (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    event_key text NOT NULL,
    entity_id uuid NOT NULL,
    action_code text NOT NULL,
    claim_event_state_code text,
    claim_event_id uuid,
    available_at timestamptz DEFAULT now() NOT NULL,
    leased_until timestamptz,
    attempt_count integer DEFAULT 0 NOT NULL,
    processed_at timestamptz,
    last_error_code text,
    CONSTRAINT publish_outbox_pkey PRIMARY KEY (id),
    CONSTRAINT publish_outbox_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT publish_outbox_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT publish_outbox_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT publish_outbox_key UNIQUE (event_key, entity_id, action_code),
    CONSTRAINT publish_outbox_action_code_check CHECK (action_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT publish_outbox_attempt_count_check CHECK (attempt_count >= 0),
    CONSTRAINT publish_outbox_last_error_code_check CHECK (last_error_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT publish_outbox_check1 CHECK ((claim_event_id IS NULL) = (claim_event_state_code IS NULL)),
    CONSTRAINT publish_outbox_claim_event_fkey FOREIGN KEY (claim_event_id, claim_event_state_code) REFERENCES claim_event(id, state_code)
);
COMMENT ON TABLE publish_outbox IS 'Durable queue of refreshes for a changed record and its dependent pages.';
CREATE INDEX publish_outbox_entity_id_idx ON publish_outbox (entity_id);
CREATE INDEX publish_outbox_claim_event_id_idx ON publish_outbox (claim_event_id);
CREATE INDEX publish_outbox_pending_idx ON publish_outbox (available_at) WHERE processed_at IS NULL;
CREATE TRIGGER publish_outbox_audit BEFORE UPDATE ON publish_outbox
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- data_release
CREATE TABLE data_release (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    version text NOT NULL,
    schema_version text NOT NULL,
    as_of_date date NOT NULL,
    ledger_cutoff_at timestamptz NOT NULL,
    previous_release_id uuid,
    chain_root_hash bytea,
    workflow_state_code text NOT NULL,
    published_at timestamptz,
    CONSTRAINT data_release_pkey PRIMARY KEY (id),
    CONSTRAINT data_release_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT data_release_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT data_release_previous_release_id_fkey FOREIGN KEY (previous_release_id) REFERENCES data_release(id),
    CONSTRAINT data_release_version_key UNIQUE (version),
    CONSTRAINT data_release_chain_root_hash_check CHECK (octet_length(chain_root_hash) = 32)
);
COMMENT ON TABLE data_release IS 'One versioned public data snapshot (monthly release).';
CREATE INDEX data_release_previous_release_id_idx ON data_release (previous_release_id);
CREATE TRIGGER data_release_audit BEFORE UPDATE ON data_release
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- data_release_file
CREATE TABLE data_release_file (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    release_id uuid NOT NULL,
    file_path text NOT NULL,
    dataset_code text NOT NULL,
    format_code text NOT NULL,
    public_object_key text NOT NULL,
    sha256 bytea NOT NULL,
    size_bytes bigint NOT NULL,
    CONSTRAINT data_release_file_pkey PRIMARY KEY (id),
    CONSTRAINT data_release_file_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT data_release_file_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT data_release_file_release_id_fkey FOREIGN KEY (release_id) REFERENCES data_release(id),
    CONSTRAINT data_release_file_key UNIQUE (release_id, file_path),
    CONSTRAINT data_release_file_dataset_code_check CHECK (dataset_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT data_release_file_format_code_check CHECK (format_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT data_release_file_sha256_check CHECK (octet_length(sha256) = 32),
    CONSTRAINT data_release_file_size_bytes_check CHECK (size_bytes >= 0)
);
COMMENT ON TABLE data_release_file IS 'One file in a data release.';
CREATE TRIGGER data_release_file_audit BEFORE UPDATE ON data_release_file
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- field_observation
CREATE TABLE field_observation (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    visit_kind_code text NOT NULL,
    ward_id uuid,
    work_id uuid,
    observation_key text NOT NULL,
    CONSTRAINT field_observation_pkey PRIMARY KEY (id),
    CONSTRAINT field_observation_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT field_observation_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT field_observation_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT field_observation_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT field_observation_ward_id_fkey FOREIGN KEY (ward_id) REFERENCES entity(id),
    CONSTRAINT field_observation_work_id_fkey FOREIGN KEY (work_id) REFERENCES entity(id),
    CONSTRAINT field_observation_key UNIQUE (state_code, observation_key),
    CONSTRAINT field_observation_visit_kind_code_check CHECK (visit_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT field_observation_check1 CHECK (visit_kind_code <> 'ward_sabha_visit' OR ward_id IS NOT NULL),
    CONSTRAINT field_observation_check2 CHECK (visit_kind_code <> 'work_site_check' OR work_id IS NOT NULL)
);
COMMENT ON TABLE field_observation IS 'Sourced field update: ward sabha visit, work site check or record check. Shown beside official facts, never in place of them.';
CREATE INDEX field_observation_ward_id_idx ON field_observation (ward_id);
CREATE INDEX field_observation_work_id_idx ON field_observation (work_id);
CREATE TRIGGER field_observation_audit BEFORE UPDATE ON field_observation
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER field_observation_own_entity BEFORE INSERT OR UPDATE ON field_observation
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('field_observation', 'state_code');
CREATE TRIGGER field_observation_entity_types BEFORE INSERT OR UPDATE ON field_observation
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('ward_id', 'ward', 'work_id', 'work');

-- field_observation_source
CREATE TABLE field_observation_source (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    observation_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    source_locators jsonb,
    CONSTRAINT field_observation_source_pkey PRIMARY KEY (id),
    CONSTRAINT field_observation_source_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT field_observation_source_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT field_observation_source_observation_id_fkey FOREIGN KEY (observation_id) REFERENCES field_observation(id),
    CONSTRAINT field_observation_source_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT field_observation_source_key UNIQUE (observation_id, source_record_id)
);
COMMENT ON TABLE field_observation_source IS 'Photo or document behind one field observation.';
CREATE INDEX field_observation_source_source_record_id_idx ON field_observation_source (source_record_id);
CREATE TRIGGER field_observation_source_audit BEFORE UPDATE ON field_observation_source
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER field_observation_source_entity_types BEFORE INSERT OR UPDATE ON field_observation_source
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- council_meeting
CREATE TABLE council_meeting (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    local_body_id uuid NOT NULL,
    meeting_key text NOT NULL,
    CONSTRAINT council_meeting_pkey PRIMARY KEY (id),
    CONSTRAINT council_meeting_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT council_meeting_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT council_meeting_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT council_meeting_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT council_meeting_local_body_id_fkey FOREIGN KEY (local_body_id) REFERENCES entity(id),
    CONSTRAINT council_meeting_key UNIQUE (state_code, local_body_id, meeting_key)
);
COMMENT ON TABLE council_meeting IS 'One meeting of a local council (later feature).';
CREATE TRIGGER council_meeting_audit BEFORE UPDATE ON council_meeting
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER council_meeting_own_entity BEFORE INSERT OR UPDATE ON council_meeting
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('council_meeting', 'state_code');
CREATE TRIGGER council_meeting_entity_types BEFORE INSERT OR UPDATE ON council_meeting
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('local_body_id', 'local_body');

-- council_decision
CREATE TABLE council_decision (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    meeting_id uuid NOT NULL,
    decision_key text NOT NULL,
    CONSTRAINT council_decision_pkey PRIMARY KEY (id),
    CONSTRAINT council_decision_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT council_decision_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT council_decision_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT council_decision_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT council_decision_meeting_id_fkey FOREIGN KEY (meeting_id) REFERENCES entity(id),
    CONSTRAINT council_decision_key UNIQUE (state_code, meeting_id, decision_key)
);
COMMENT ON TABLE council_decision IS 'One item in a council meeting''s minutes (later feature).';
CREATE TRIGGER council_decision_audit BEFORE UPDATE ON council_decision
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER council_decision_own_entity BEFORE INSERT OR UPDATE ON council_decision
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('council_decision', 'state_code');
CREATE TRIGGER council_decision_entity_types BEFORE INSERT OR UPDATE ON council_decision
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('meeting_id', 'council_meeting');

ALTER TABLE claim_event ADD CONSTRAINT claim_event_report_id_fkey
    FOREIGN KEY (report_id) REFERENCES report(id);
CREATE INDEX claim_event_report_id_idx ON claim_event (report_id);
ALTER TABLE review_task ADD CONSTRAINT review_task_report_id_fkey
    FOREIGN KEY (report_id) REFERENCES report(id);
