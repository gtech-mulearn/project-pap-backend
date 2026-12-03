-- 0007: source records, page text, images, the append-only claims ledger and its events.
-- claim checks its hash chain on insert (contiguous chain_seq, prev_hash = predecessor's hash,
-- same entity and field when superseding, routing key equals the entity's). The hash itself is
-- computed by the importer; verify_chain recomputes it.
-- FKs to draft_claim and check_entry are added in 0008, to report in 0009.

-- source_record
CREATE TABLE source_record (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    sha256 bytea NOT NULL,
    archive_key text NOT NULL,
    media_type text NOT NULL,
    size_bytes bigint NOT NULL,
    record_type_code text NOT NULL,
    title jsonb,
    issuer_name jsonb,
    official_reference text,
    document_on date,
    original_url text,
    page_count integer,
    language_tags text[] DEFAULT '{}'::text[] NOT NULL,
    licence_code text NOT NULL,
    licence_url text,
    publishable boolean DEFAULT false NOT NULL,
    collected_at timestamptz NOT NULL,
    description jsonb,
    acquired_via_code text NOT NULL,
    internal_note text,
    issuer_org_id uuid,
    attribution jsonb,
    last_unchanged_at timestamptz,
    CONSTRAINT source_record_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT source_record_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT source_record_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT source_record_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT source_record_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT source_record_issuer_org_id_fkey FOREIGN KEY (issuer_org_id) REFERENCES entity(id),
    CONSTRAINT source_record_key UNIQUE (state_code, sha256),
    CONSTRAINT source_record_sha256_check CHECK (octet_length(sha256) = 32),
    CONSTRAINT source_record_size_bytes_check CHECK (size_bytes >= 0),
    CONSTRAINT source_record_record_type_code_check CHECK (record_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT source_record_page_count_check CHECK (page_count > 0),
    CONSTRAINT source_record_licence_code_check CHECK (licence_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT source_record_acquired_via_code_check CHECK (acquired_via_code ~ '^[a-z][a-z0-9_]*$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE source_record IS 'Private. One record per exact stored bytes (SHA-256). The public reads source_current.';
CREATE INDEX source_record_issuer_org_id_idx ON source_record (issuer_org_id);
CREATE TRIGGER source_record_audit BEFORE UPDATE ON source_record
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER source_record_own_entity BEFORE INSERT OR UPDATE ON source_record
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('source_record', 'state_code');
CREATE TRIGGER source_record_entity_types BEFORE INSERT OR UPDATE ON source_record
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('issuer_org_id', 'organisation');
CREATE TRIGGER source_record_frozen BEFORE UPDATE ON source_record
    FOR EACH ROW EXECUTE FUNCTION pap_reject_column_change('state_code', 'sha256', 'archive_key', 'size_bytes', 'media_type');

-- source_current
CREATE TABLE source_current (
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
    hash12 text,
    record_type_code text,
    title jsonb,
    issuer_name jsonb,
    official_reference text,
    document_on date,
    original_url text,
    page_count integer,
    language_tags text[],
    licence_code text,
    public_copy_key text,
    sha256_hex text,
    media_type text,
    size_bytes bigint,
    issuer_org_id uuid,
    attribution jsonb,
    collected_at timestamptz,
    last_unchanged_at timestamptz,
    has_searchable_text boolean,
    CONSTRAINT source_current_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT source_current_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT source_current_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT source_current_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT source_current_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT source_current_issuer_org_id_fkey FOREIGN KEY (issuer_org_id) REFERENCES entity(id),
    CONSTRAINT source_current_key UNIQUE (entity_id, state_code),
    CONSTRAINT source_current_hash12_check CHECK (hash12 ~ '^[0-9a-f]{12}$'),
    CONSTRAINT source_current_record_type_code_check CHECK (record_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT source_current_licence_code_check CHECK (licence_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT source_current_sha256_hex_check CHECK (sha256_hex ~ '^[0-9a-f]{64}$')
) PARTITION BY LIST (state_code);
COMMENT ON TABLE source_current IS 'Published projection: public source metadata for /source/{hash12} and citations. Never exposes the archive key.';
CREATE INDEX source_current_issuer_org_id_idx ON source_current (issuer_org_id);
CREATE INDEX source_current_public_id_idx ON source_current (public_id);
CREATE INDEX source_current_hash12_idx ON source_current (hash12);
CREATE TRIGGER source_current_audit BEFORE UPDATE ON source_current
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- source_page_text
CREATE TABLE source_page_text (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    source_record_id uuid NOT NULL,
    page_number integer NOT NULL,
    language_tag text NOT NULL,
    text_method_code text NOT NULL,
    page_text text NOT NULL,
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig,page_text)) STORED,
    CONSTRAINT source_page_text_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT source_page_text_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT source_page_text_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT source_page_text_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT source_page_text_key UNIQUE (state_code, source_record_id, page_number, language_tag),
    CONSTRAINT source_page_text_page_number_check CHECK (page_number > 0),
    CONSTRAINT source_page_text_language_tag_check CHECK (language_tag ~ '^[a-z]{2,3}(-[A-Za-z0-9]+)*$'),
    CONSTRAINT source_page_text_text_method_code_check CHECK (text_method_code IN ('text_layer', 'ocr', 'legacy_font_converted')),
    CONSTRAINT source_page_text_source_record_fkey FOREIGN KEY (source_record_id, state_code) REFERENCES source_record(id, state_code)
) PARTITION BY LIST (state_code);
COMMENT ON TABLE source_page_text IS 'Searchable text of one page of a stored document. Rebuilt from the archive; never a fact.';
CREATE INDEX source_page_text_search_idx ON source_page_text USING gin (search_vector);
CREATE TRIGGER source_page_text_audit BEFORE UPDATE ON source_page_text
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- entity_image
CREATE TABLE entity_image (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    subject_id uuid NOT NULL,
    source_record_id uuid NOT NULL,
    image_role_code text NOT NULL,
    image_key text NOT NULL,
    CONSTRAINT entity_image_pkey PRIMARY KEY (id),
    CONSTRAINT entity_image_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT entity_image_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT entity_image_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT entity_image_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT entity_image_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES entity(id),
    CONSTRAINT entity_image_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT entity_image_key UNIQUE (state_code, subject_id, image_role_code, image_key),
    CONSTRAINT entity_image_image_role_code_check CHECK (image_role_code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE entity_image IS 'Image shown for a record. The file is a source_record; unpublished until its licence and credit are recorded.';
CREATE INDEX entity_image_source_record_id_idx ON entity_image (source_record_id);
CREATE TRIGGER entity_image_audit BEFORE UPDATE ON entity_image
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER entity_image_own_entity BEFORE INSERT OR UPDATE ON entity_image
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('entity_image', 'state_code');
CREATE TRIGGER entity_image_entity_types BEFORE INSERT OR UPDATE ON entity_image
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('subject_id', 'state,district,constituency,local_body,ward,work,person,party', 'source_record_id', 'source_record');

-- claim
CREATE TABLE claim (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    entity_id uuid NOT NULL,
    scope_place_id uuid,
    field_key text NOT NULL,
    value jsonb NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    source_record_id uuid NOT NULL,
    source_locator jsonb NOT NULL,
    source_kind_code text NOT NULL,
    extracted_by_user_id uuid,
    draft_claim_id uuid,
    supersedes_claim_id uuid,
    supersession_reason jsonb,
    schema_version text NOT NULL,
    publishable boolean NOT NULL,
    machine_translated boolean DEFAULT false NOT NULL,
    append_key text NOT NULL,
    chain_seq bigint NOT NULL,
    prev_hash bytea,
    hash bytea NOT NULL,
    CONSTRAINT claim_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT claim_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT claim_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT claim_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT claim_entity_id_fkey FOREIGN KEY (entity_id) REFERENCES entity(id),
    CONSTRAINT claim_scope_place_id_fkey FOREIGN KEY (scope_place_id) REFERENCES entity(id),
    CONSTRAINT claim_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT claim_extracted_by_user_id_fkey FOREIGN KEY (extracted_by_user_id) REFERENCES "user"(id),
    CONSTRAINT claim_key1 UNIQUE (state_code, entity_id, field_key, chain_seq),
    CONSTRAINT claim_key2 UNIQUE (state_code, append_key),
    CONSTRAINT claim_field_key_check CHECK (field_key ~ '^[a-z][a-z0-9_]*(\.[a-z]{2,3}(-[A-Za-z0-9]+)*)?$'),
    CONSTRAINT claim_source_kind_code_check CHECK (source_kind_code IN ('official_api', 'official_document', 'community_data', 'observation', 'editorial')),
    CONSTRAINT claim_chain_seq_check CHECK (chain_seq > 0),
    CONSTRAINT claim_prev_hash_check CHECK (octet_length(prev_hash) = 32),
    CONSTRAINT claim_hash_check CHECK (octet_length(hash) = 32),
    CONSTRAINT claim_check1 CHECK (valid_to IS NULL OR valid_to > valid_from),
    CONSTRAINT claim_check2 CHECK (supersedes_claim_id IS NULL OR supersession_reason IS NOT NULL),
    CONSTRAINT claim_check3 CHECK ((chain_seq = 1) = (prev_hash IS NULL)),
    CONSTRAINT claim_supersedes_fkey FOREIGN KEY (supersedes_claim_id, state_code) REFERENCES claim(id, state_code)
) PARTITION BY LIST (state_code);
COMMENT ON TABLE claim IS 'Append-only ledger. One dated, sourced value for an entity''s field; the record of truth. created_at is published as recorded_at.';
CREATE INDEX claim_scope_place_id_idx ON claim (scope_place_id);
CREATE INDEX claim_source_record_id_idx ON claim (source_record_id);
CREATE INDEX claim_extracted_by_user_id_idx ON claim (extracted_by_user_id);
CREATE INDEX claim_entity_field_idx ON claim (entity_id, field_key, valid_from);
CREATE TRIGGER claim_append_only BEFORE UPDATE OR DELETE ON claim
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- claim_event
CREATE TABLE claim_event (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    claim_id uuid NOT NULL,
    event_type_code text NOT NULL,
    check_entry_id uuid,
    related_claim_id uuid,
    report_id uuid,
    reason jsonb,
    event_key text NOT NULL,
    CONSTRAINT claim_event_pkey PRIMARY KEY (id, state_code),
    CONSTRAINT claim_event_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT claim_event_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT claim_event_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT claim_event_key UNIQUE (state_code, event_key),
    CONSTRAINT claim_event_event_type_code_check CHECK (event_type_code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT claim_event_check1 CHECK (event_type_code NOT IN ('match', 'mismatch') OR check_entry_id IS NOT NULL),
    CONSTRAINT claim_event_claim_fkey FOREIGN KEY (claim_id, state_code) REFERENCES claim(id, state_code),
    CONSTRAINT claim_event_related_claim_fkey FOREIGN KEY (related_claim_id, state_code) REFERENCES claim(id, state_code)
) PARTITION BY LIST (state_code);
COMMENT ON TABLE claim_event IS 'Append-only. Verification, publication and correction actions on a claim. created_by is the actor.';
CREATE INDEX claim_event_claim_id_idx ON claim_event (claim_id);
CREATE TRIGGER claim_event_append_only BEFORE UPDATE OR DELETE ON claim_event
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

CREATE FUNCTION pap_check_claim_chain() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    entity_state text;
    prev bytea;
    sup record;
BEGIN
    SELECT state_code INTO entity_state FROM entity WHERE id = NEW.entity_id;
    IF entity_state IS DISTINCT FROM NEW.state_code THEN
        RAISE EXCEPTION 'claim.state_code % must equal the entity''s routing key %', NEW.state_code, entity_state
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.chain_seq > 1 THEN
        SELECT hash INTO prev FROM claim
         WHERE state_code = NEW.state_code AND entity_id = NEW.entity_id
           AND field_key = NEW.field_key AND chain_seq = NEW.chain_seq - 1;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'claim chain gap: no chain_seq % for this entity and field', NEW.chain_seq - 1
                USING ERRCODE = 'check_violation';
        END IF;
        IF prev IS DISTINCT FROM NEW.prev_hash THEN
            RAISE EXCEPTION 'claim prev_hash does not match the hash of chain_seq %', NEW.chain_seq - 1
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF NEW.supersedes_claim_id IS NOT NULL THEN
        SELECT entity_id, field_key INTO sup FROM claim
         WHERE id = NEW.supersedes_claim_id AND state_code = NEW.state_code;
        IF sup.entity_id IS DISTINCT FROM NEW.entity_id OR sup.field_key IS DISTINCT FROM NEW.field_key THEN
            RAISE EXCEPTION 'a claim can only supersede a claim on the same entity and field'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_claim_chain() IS 'BEFORE INSERT on claim: routing key, contiguous chain and predecessor hash, same-field supersession.';
CREATE TRIGGER claim_chain BEFORE INSERT ON claim
    FOR EACH ROW EXECUTE FUNCTION pap_check_claim_chain();

-- Partitions of the new partitioned tables for every state already registered.
SELECT pap_create_state_partition(state_code) FROM state ORDER BY state_code;
