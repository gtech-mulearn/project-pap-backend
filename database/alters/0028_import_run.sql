-- 0028: the record of every import from a connected live spreadsheet (/staff/v1/live-imports).
--
-- An admin previews what the sheet would change, approves it and confirms. The preview is kept
-- outside the database. Only a confirmed import writes here: one row, in the same transaction
-- as the data it saved. A confirmed import that failed is written too, on its own, because the
-- data it would have saved was undone.
--
-- created_by is the admin who confirmed. The claims themselves stay recorded as the importer
-- (only the importer writes loader claims); batch_id links the two.

CREATE TABLE import_run (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    sheet_code text NOT NULL,
    sheet_name text NOT NULL,
    sheet_url text NOT NULL,
    file_sha256 bytea NOT NULL,
    fetched_at timestamptz NOT NULL,
    approved_at timestamptz NOT NULL,
    state_code text NOT NULL,
    batch_id uuid,
    outcome_code text NOT NULL,
    summary jsonb NOT NULL,
    records jsonb NOT NULL DEFAULT '[]'::jsonb,
    problem text,
    CONSTRAINT import_run_pkey PRIMARY KEY (id),
    CONSTRAINT import_run_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT import_run_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT import_run_batch_id_fkey FOREIGN KEY (batch_id) REFERENCES import_batch(id),
    CONSTRAINT import_run_file_sha256_check CHECK (octet_length(file_sha256) = 32),
    CONSTRAINT import_run_outcome_code_check CHECK (outcome_code IN ('imported', 'failed')),
    CONSTRAINT import_run_problem_check CHECK (outcome_code = 'imported' OR problem IS NOT NULL),
    CONSTRAINT import_run_records_check CHECK (jsonb_typeof(records) = 'array')
);
COMMENT ON TABLE import_run IS
    'Private, append-only. One confirmed import from a live spreadsheet: who, when, from where, and every record it added, changed or left out.';
CREATE INDEX import_run_created_at_idx ON import_run (created_at DESC);
CREATE INDEX import_run_created_by_idx ON import_run (created_by);
CREATE INDEX import_run_batch_id_idx ON import_run (batch_id);
CREATE TRIGGER import_run_append_only BEFORE UPDATE OR DELETE ON import_run
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

GRANT SELECT, INSERT ON import_run TO staff_edit;
