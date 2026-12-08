-- 0008: adapter runs, import batches, sheets, files and rows, drafts, review tasks, blind
-- checks, external IDs, the merge queue, merge log and person redirects.
-- Adds the FKs from person_match_input, claim and claim_event to these tables.

-- adapter_run
CREATE TABLE adapter_run (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    adapter_key text NOT NULL,
    run_key text NOT NULL,
    scope_place_id uuid,
    input_url text,
    source_record_id uuid,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    outcome_code text NOT NULL,
    attempt_count integer DEFAULT 0 NOT NULL,
    error_code text,
    CONSTRAINT adapter_run_pkey PRIMARY KEY (id),
    CONSTRAINT adapter_run_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT adapter_run_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT adapter_run_scope_place_id_fkey FOREIGN KEY (scope_place_id) REFERENCES entity(id),
    CONSTRAINT adapter_run_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT adapter_run_key UNIQUE (adapter_key, run_key),
    CONSTRAINT adapter_run_adapter_key_check CHECK (adapter_key ~ '^[a-z][a-z0-9_.]*$'),
    CONSTRAINT adapter_run_outcome_code_check CHECK (outcome_code IN ('running', 'succeeded', 'unchanged', 'failed', 'quarantined')),
    CONSTRAINT adapter_run_attempt_count_check CHECK (attempt_count >= 0),
    CONSTRAINT adapter_run_error_code_check CHECK (error_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE adapter_run IS 'Private. One scheduled or manual adapter invocation.';
CREATE INDEX adapter_run_scope_place_id_idx ON adapter_run (scope_place_id);
CREATE INDEX adapter_run_source_record_id_idx ON adapter_run (source_record_id);
CREATE INDEX adapter_run_health_idx ON adapter_run (adapter_key, started_at DESC);
CREATE TRIGGER adapter_run_audit BEFORE UPDATE ON adapter_run
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER adapter_run_entity_types BEFORE INSERT OR UPDATE ON adapter_run
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- import_batch
CREATE TABLE import_batch (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    batch_key text NOT NULL,
    input_source_id uuid,
    adapter_run_id uuid,
    scope_place_id uuid,
    schema_version text NOT NULL,
    workflow_state_code text NOT NULL,
    validation_report_key text,
    validated_at timestamptz,
    open_data_consent_at timestamptz,
    CONSTRAINT import_batch_pkey PRIMARY KEY (id),
    CONSTRAINT import_batch_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT import_batch_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT import_batch_input_source_id_fkey FOREIGN KEY (input_source_id) REFERENCES entity(id),
    CONSTRAINT import_batch_adapter_run_id_fkey FOREIGN KEY (adapter_run_id) REFERENCES adapter_run(id),
    CONSTRAINT import_batch_scope_place_id_fkey FOREIGN KEY (scope_place_id) REFERENCES entity(id),
    CONSTRAINT import_batch_batch_key_key UNIQUE (batch_key),
    CONSTRAINT import_batch_workflow_state_code_check CHECK (workflow_state_code IN ('received', 'rejected', 'accepted', 'queued')),
    CONSTRAINT import_batch_check1 CHECK (adapter_run_id IS NOT NULL OR open_data_consent_at IS NOT NULL)
);
COMMENT ON TABLE import_batch IS 'One workbook upload or adapter input, accepted or rejected as a unit. created_by is the submitter.';
CREATE INDEX import_batch_input_source_id_idx ON import_batch (input_source_id);
CREATE INDEX import_batch_adapter_run_id_idx ON import_batch (adapter_run_id);
CREATE INDEX import_batch_scope_place_id_idx ON import_batch (scope_place_id);
CREATE TRIGGER import_batch_audit BEFORE UPDATE ON import_batch
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER import_batch_entity_types BEFORE INSERT OR UPDATE ON import_batch
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('input_source_id', 'source_record', 'scope_place_id', 'state,district');

-- import_sheet
CREATE TABLE import_sheet (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    batch_id uuid NOT NULL,
    sheet_name text NOT NULL,
    sheet_kind_code text NOT NULL,
    sheet_position smallint NOT NULL,
    data_row_count integer NOT NULL,
    skipped_row_count integer NOT NULL,
    workflow_state_code text NOT NULL,
    CONSTRAINT import_sheet_pkey PRIMARY KEY (id),
    CONSTRAINT import_sheet_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT import_sheet_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT import_sheet_batch_id_fkey FOREIGN KEY (batch_id) REFERENCES import_batch(id),
    CONSTRAINT import_sheet_key UNIQUE (batch_id, sheet_name),
    CONSTRAINT import_sheet_sheet_kind_code_check CHECK (sheet_kind_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT import_sheet_sheet_position_check CHECK (sheet_position >= 0),
    CONSTRAINT import_sheet_data_row_count_check CHECK (data_row_count >= 0),
    CONSTRAINT import_sheet_skipped_row_count_check CHECK (skipped_row_count >= 0),
    CONSTRAINT import_sheet_workflow_state_code_check CHECK (workflow_state_code IN ('received', 'rejected', 'accepted'))
);
COMMENT ON TABLE import_sheet IS 'One sheet of an uploaded workbook.';
CREATE TRIGGER import_sheet_audit BEFORE UPDATE ON import_sheet
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- import_batch_file
CREATE TABLE import_batch_file (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    batch_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    original_file_name text NOT NULL,
    file_role_code text NOT NULL,
    CONSTRAINT import_batch_file_pkey PRIMARY KEY (id),
    CONSTRAINT import_batch_file_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT import_batch_file_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT import_batch_file_batch_id_fkey FOREIGN KEY (batch_id) REFERENCES import_batch(id),
    CONSTRAINT import_batch_file_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT import_batch_file_key UNIQUE (batch_id, original_file_name),
    CONSTRAINT import_batch_file_file_role_code_check CHECK (file_role_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE import_batch_file IS 'One file sent with a batch: the workbook, a document or a photo.';
CREATE INDEX import_batch_file_source_record_id_idx ON import_batch_file (source_record_id);
CREATE TRIGGER import_batch_file_audit BEFORE UPDATE ON import_batch_file
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER import_batch_file_entity_types BEFORE INSERT OR UPDATE ON import_batch_file
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- import_row
CREATE TABLE import_row (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    batch_id uuid NOT NULL,
    sheet_id uuid,
    row_key text NOT NULL,
    input_locator jsonb NOT NULL,
    source_record_id uuid,
    source_file_name text,
    source_locator jsonb,
    matched_entity_id uuid,
    mapped_values jsonb NOT NULL,
    submitter_note text,
    workflow_state_code text NOT NULL,
    CONSTRAINT import_row_pkey PRIMARY KEY (id),
    CONSTRAINT import_row_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT import_row_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT import_row_batch_id_fkey FOREIGN KEY (batch_id) REFERENCES import_batch(id),
    CONSTRAINT import_row_sheet_id_fkey FOREIGN KEY (sheet_id) REFERENCES import_sheet(id),
    CONSTRAINT import_row_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT import_row_matched_entity_id_fkey FOREIGN KEY (matched_entity_id) REFERENCES entity(id),
    CONSTRAINT import_row_key UNIQUE (batch_id, row_key)
);
COMMENT ON TABLE import_row IS 'One validated input row or adapter record.';
CREATE INDEX import_row_sheet_id_idx ON import_row (sheet_id);
CREATE INDEX import_row_source_record_id_idx ON import_row (source_record_id);
CREATE INDEX import_row_matched_entity_id_idx ON import_row (matched_entity_id);
CREATE TRIGGER import_row_audit BEFORE UPDATE ON import_row
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER import_row_entity_types BEFORE INSERT OR UPDATE ON import_row
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- draft_claim
CREATE TABLE draft_claim (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    draft_key text NOT NULL,
    entity_id uuid NOT NULL,
    field_key text NOT NULL,
    proposed_value jsonb NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    source_record_id uuid NOT NULL,
    source_locator jsonb NOT NULL,
    source_kind_code text NOT NULL,
    schema_version text NOT NULL,
    import_row_id uuid,
    origin_code text NOT NULL,
    confirmed_by_user_id uuid,
    workflow_state_code text NOT NULL,
    confirmed_at timestamptz,
    CONSTRAINT draft_claim_pkey PRIMARY KEY (id),
    CONSTRAINT draft_claim_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT draft_claim_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT draft_claim_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT draft_claim_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT draft_claim_import_row_id_fkey FOREIGN KEY (import_row_id) REFERENCES import_row(id),
    CONSTRAINT draft_claim_confirmed_by_user_id_fkey FOREIGN KEY (confirmed_by_user_id) REFERENCES "user"(id),
    CONSTRAINT draft_claim_draft_key_key UNIQUE (draft_key),
    CONSTRAINT draft_claim_source_kind_code_check CHECK (source_kind_code IN ('official_api', 'official_document', 'community_data', 'observation', 'editorial')),
    CONSTRAINT draft_claim_origin_code_check CHECK (origin_code IN ('human', 'adapter', 'ocr', 'ai', 'machine_translation')),
    CONSTRAINT draft_claim_workflow_state_code_check CHECK (workflow_state_code IN ('draft', 'confirmed', 'imported', 'rejected')),
    CONSTRAINT draft_claim_check1 CHECK ((confirmed_at IS NULL) = (confirmed_by_user_id IS NULL)),
    CONSTRAINT draft_claim_check2 CHECK (valid_to IS NULL OR valid_to > valid_from),
    CONSTRAINT draft_claim_check3 CHECK (origin_code NOT IN ('ocr', 'ai', 'machine_translation') OR workflow_state_code NOT IN ('confirmed', 'imported') OR confirmed_by_user_id IS NOT NULL)
);
COMMENT ON TABLE draft_claim IS 'Private candidate value. OCR, AI and machine-translation output starts here and needs a person''s confirmation.';
CREATE INDEX draft_claim_entity_id_idx ON draft_claim (entity_id);
CREATE INDEX draft_claim_source_record_id_idx ON draft_claim (source_record_id);
CREATE INDEX draft_claim_import_row_id_idx ON draft_claim (import_row_id);
CREATE INDEX draft_claim_confirmed_by_user_id_idx ON draft_claim (confirmed_by_user_id);
CREATE TRIGGER draft_claim_audit BEFORE UPDATE ON draft_claim
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER draft_claim_entity_types BEFORE INSERT OR UPDATE ON draft_claim
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- merge_queue_item
CREATE TABLE merge_queue_item (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    import_row_id uuid NOT NULL,
    candidate_person_ids uuid[] NOT NULL,
    match_signal_codes text[] DEFAULT '{}'::text[] NOT NULL,
    workflow_state_code text NOT NULL,
    resolved_at timestamptz,
    resolved_by_user_id uuid,
    resolution_code text,
    resolved_person_id uuid,
    CONSTRAINT merge_queue_item_pkey PRIMARY KEY (id),
    CONSTRAINT merge_queue_item_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT merge_queue_item_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT merge_queue_item_import_row_id_fkey FOREIGN KEY (import_row_id) REFERENCES import_row(id),
    CONSTRAINT merge_queue_item_resolved_by_user_id_fkey FOREIGN KEY (resolved_by_user_id) REFERENCES "user"(id),
    CONSTRAINT merge_queue_item_resolved_person_id_fkey FOREIGN KEY (resolved_person_id) REFERENCES entity(id),
    CONSTRAINT merge_queue_item_workflow_state_code_check CHECK (workflow_state_code IN ('open', 'resolved')),
    CONSTRAINT merge_queue_item_resolution_code_check CHECK (resolution_code IN ('match_existing', 'mint_new', 'reject')),
    CONSTRAINT merge_queue_item_check1 CHECK ((workflow_state_code = 'resolved') = (resolved_at IS NOT NULL AND resolved_by_user_id IS NOT NULL AND resolution_code IS NOT NULL))
);
COMMENT ON TABLE merge_queue_item IS 'Private queue for uncertain person matches.';
CREATE INDEX merge_queue_item_import_row_id_idx ON merge_queue_item (import_row_id);
CREATE INDEX merge_queue_item_resolved_by_user_id_idx ON merge_queue_item (resolved_by_user_id);
CREATE INDEX merge_queue_item_resolved_person_id_idx ON merge_queue_item (resolved_person_id);
CREATE TRIGGER merge_queue_item_audit BEFORE UPDATE ON merge_queue_item
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER merge_queue_item_entity_types BEFORE INSERT OR UPDATE ON merge_queue_item
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('resolved_person_id', 'person');

-- review_task
CREATE TABLE review_task (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    task_key text NOT NULL,
    task_type_code text NOT NULL,
    draft_claim_id uuid,
    claim_state_code text,
    claim_id uuid,
    report_id uuid,
    merge_queue_item_id uuid,
    required_role_id uuid NOT NULL,
    assigned_user_id uuid,
    scope_place_id uuid NOT NULL,
    workflow_state_code text NOT NULL,
    resolved_at timestamptz,
    resolution_code text,
    CONSTRAINT review_task_pkey PRIMARY KEY (id),
    CONSTRAINT review_task_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT review_task_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT review_task_draft_claim_id_fkey FOREIGN KEY (draft_claim_id) REFERENCES draft_claim(id),
    CONSTRAINT review_task_merge_queue_item_id_fkey FOREIGN KEY (merge_queue_item_id) REFERENCES merge_queue_item(id),
    CONSTRAINT review_task_required_role_id_fkey FOREIGN KEY (required_role_id) REFERENCES roles(id),
    CONSTRAINT review_task_assigned_user_id_fkey FOREIGN KEY (assigned_user_id) REFERENCES "user"(id),
    CONSTRAINT review_task_scope_place_id_fkey FOREIGN KEY (scope_place_id) REFERENCES entity(id),
    CONSTRAINT review_task_task_key_key UNIQUE (task_key),
    CONSTRAINT review_task_task_type_code_check CHECK (task_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT review_task_resolution_code_check CHECK (resolution_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT review_task_check1 CHECK (num_nonnulls(draft_claim_id, claim_id, report_id, merge_queue_item_id) = 1),
    CONSTRAINT review_task_check2 CHECK ((claim_id IS NULL) = (claim_state_code IS NULL)),
    CONSTRAINT review_task_claim_fkey FOREIGN KEY (claim_id, claim_state_code) REFERENCES claim(id, state_code)
);
COMMENT ON TABLE review_task IS 'One assignment: extraction, blind check, editor resolution, audit, report or duplicate match.';
CREATE INDEX review_task_draft_claim_id_idx ON review_task (draft_claim_id);
CREATE INDEX review_task_merge_queue_item_id_idx ON review_task (merge_queue_item_id);
CREATE INDEX review_task_required_role_id_idx ON review_task (required_role_id);
CREATE INDEX review_task_assigned_user_id_idx ON review_task (assigned_user_id);
CREATE INDEX review_task_scope_place_id_idx ON review_task (scope_place_id);
CREATE INDEX review_task_claim_id_idx ON review_task (claim_id);
CREATE INDEX review_task_report_id_idx ON review_task (report_id);
CREATE INDEX review_task_queue_idx ON review_task (workflow_state_code, required_role_id, scope_place_id);
CREATE TRIGGER review_task_audit BEFORE UPDATE ON review_task
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER review_task_entity_types BEFORE INSERT OR UPDATE ON review_task
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('scope_place_id', 'state,district');

-- check_entry
CREATE TABLE check_entry (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    review_task_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    source_locator jsonb NOT NULL,
    entered_value jsonb NOT NULL,
    CONSTRAINT check_entry_pkey PRIMARY KEY (id),
    CONSTRAINT check_entry_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT check_entry_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT check_entry_review_task_id_fkey FOREIGN KEY (review_task_id) REFERENCES review_task(id),
    CONSTRAINT check_entry_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT check_entry_key UNIQUE (review_task_id, created_by)
);
COMMENT ON TABLE check_entry IS 'Append-only. One independent blind-check answer. created_by is the checker.';
CREATE INDEX check_entry_source_record_id_idx ON check_entry (source_record_id);
CREATE TRIGGER check_entry_append_only BEFORE UPDATE OR DELETE ON check_entry
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();
CREATE TRIGGER check_entry_entity_types BEFORE INSERT OR UPDATE ON check_entry
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('source_record_id', 'source_record');

-- external_id
CREATE TABLE external_id (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    entity_id uuid NOT NULL,
    system_code text NOT NULL,
    scope_key text DEFAULT '' NOT NULL,
    external_key text NOT NULL,
    CONSTRAINT external_id_pkey PRIMARY KEY (id),
    CONSTRAINT external_id_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT external_id_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT external_id_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT external_id_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT external_id_key UNIQUE (state_code, system_code, scope_key, external_key, entity_id),
    CONSTRAINT external_id_system_code_check CHECK (system_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE external_id IS 'Mapping of an external identifier (LGD, SEC, ECI, Sansad, Wikidata, K-SMART, OCD alias) to a PAP identity.';
CREATE INDEX external_id_entity_id_idx ON external_id (entity_id);
CREATE INDEX external_id_lookup_idx ON external_id (system_code, external_key);
CREATE TRIGGER external_id_audit BEFORE UPDATE ON external_id
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- merge_log
CREATE TABLE merge_log (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    action_code text NOT NULL,
    from_person_id uuid NOT NULL,
    into_person_id uuid NOT NULL,
    reverses_merge_id uuid,
    merge_queue_item_id uuid,
    source_record_id uuid,
    reason jsonb NOT NULL,
    CONSTRAINT merge_log_pkey PRIMARY KEY (id),
    CONSTRAINT merge_log_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT merge_log_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT merge_log_from_person_id_fkey FOREIGN KEY (from_person_id) REFERENCES entity(id),
    CONSTRAINT merge_log_into_person_id_fkey FOREIGN KEY (into_person_id) REFERENCES entity(id),
    CONSTRAINT merge_log_reverses_merge_id_fkey FOREIGN KEY (reverses_merge_id) REFERENCES merge_log(id),
    CONSTRAINT merge_log_merge_queue_item_id_fkey FOREIGN KEY (merge_queue_item_id) REFERENCES merge_queue_item(id),
    CONSTRAINT merge_log_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT merge_log_action_code_check CHECK (action_code IN ('merge', 'reverse')),
    CONSTRAINT merge_log_check1 CHECK ((action_code = 'reverse') = (reverses_merge_id IS NOT NULL)),
    CONSTRAINT merge_log_check2 CHECK (from_person_id <> into_person_id)
);
COMMENT ON TABLE merge_log IS 'Append-only history of approved person merges and reversals. created_by is the editor.';
CREATE INDEX merge_log_from_person_id_idx ON merge_log (from_person_id);
CREATE INDEX merge_log_into_person_id_idx ON merge_log (into_person_id);
CREATE INDEX merge_log_reverses_merge_id_idx ON merge_log (reverses_merge_id);
CREATE INDEX merge_log_merge_queue_item_id_idx ON merge_log (merge_queue_item_id);
CREATE INDEX merge_log_source_record_id_idx ON merge_log (source_record_id);
CREATE TRIGGER merge_log_append_only BEFORE UPDATE OR DELETE ON merge_log
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();
CREATE TRIGGER merge_log_entity_types BEFORE INSERT OR UPDATE ON merge_log
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('from_person_id', 'person', 'into_person_id', 'person', 'source_record_id', 'source_record');

-- person_redirect
CREATE TABLE person_redirect (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    retired_person_id uuid NOT NULL,
    target_person_id uuid NOT NULL,
    merge_log_id uuid NOT NULL,
    CONSTRAINT person_redirect_pkey PRIMARY KEY (id),
    CONSTRAINT person_redirect_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT person_redirect_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT person_redirect_retired_person_id_fkey FOREIGN KEY (retired_person_id) REFERENCES entity(id),
    CONSTRAINT person_redirect_target_person_id_fkey FOREIGN KEY (target_person_id) REFERENCES entity(id),
    CONSTRAINT person_redirect_merge_log_id_fkey FOREIGN KEY (merge_log_id) REFERENCES merge_log(id),
    CONSTRAINT person_redirect_retired_person_id_key UNIQUE (retired_person_id),
    CONSTRAINT person_redirect_check1 CHECK (retired_person_id <> target_person_id)
);
COMMENT ON TABLE person_redirect IS 'Rebuildable lookup of current person redirects, derived from merge_log.';
CREATE INDEX person_redirect_target_person_id_idx ON person_redirect (target_person_id);
CREATE INDEX person_redirect_merge_log_id_idx ON person_redirect (merge_log_id);
CREATE TRIGGER person_redirect_audit BEFORE UPDATE ON person_redirect
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER person_redirect_entity_types BEFORE INSERT OR UPDATE ON person_redirect
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('retired_person_id', 'person', 'target_person_id', 'person');

ALTER TABLE person_match_input ADD CONSTRAINT person_match_input_import_row_id_fkey
    FOREIGN KEY (import_row_id) REFERENCES import_row(id);
ALTER TABLE claim ADD CONSTRAINT claim_draft_claim_id_fkey
    FOREIGN KEY (draft_claim_id) REFERENCES draft_claim(id);
CREATE INDEX claim_draft_claim_id_idx ON claim (draft_claim_id);
ALTER TABLE claim_event ADD CONSTRAINT claim_event_check_entry_id_fkey
    FOREIGN KEY (check_entry_id) REFERENCES check_entry(id);
