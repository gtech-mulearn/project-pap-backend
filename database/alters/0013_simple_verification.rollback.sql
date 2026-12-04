-- Rollback 0013: recreate the blind-check structures dropped by 0013_simple_verification.sql.
-- The tables come back empty. Existing 'verified' events stay: the old rule only required a
-- check entry on 'match' and 'mismatch' events.

DROP INDEX IF EXISTS claim_event_one_verified_idx;
COMMENT ON TABLE claim_event IS 'Append-only. Verification, publication and correction actions on a claim. created_by is the actor.';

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
    CONSTRAINT review_task_claim_fkey FOREIGN KEY (claim_id, claim_state_code) REFERENCES claim(id, state_code),
    CONSTRAINT review_task_report_id_fkey FOREIGN KEY (report_id) REFERENCES report(id)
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

-- claim: the draft pointer
ALTER TABLE claim ADD COLUMN draft_claim_id uuid;
ALTER TABLE claim ADD CONSTRAINT claim_draft_claim_id_fkey
    FOREIGN KEY (draft_claim_id) REFERENCES draft_claim(id);
CREATE INDEX claim_draft_claim_id_idx ON claim (draft_claim_id);

-- claim_event: the check entry pointer and its rule
ALTER TABLE claim_event ADD COLUMN check_entry_id uuid;
ALTER TABLE claim_event ADD CONSTRAINT claim_event_check_entry_id_fkey
    FOREIGN KEY (check_entry_id) REFERENCES check_entry(id);
ALTER TABLE claim_event ADD CONSTRAINT claim_event_check1
    CHECK (event_type_code NOT IN ('match', 'mismatch') OR check_entry_id IS NOT NULL);
