-- 0026: the public map: settings, shape uploads that wait for an admin, and read access.
--
-- Owner decisions, 23 Dec 2026: people find their area on a map; an editor uploads and checks
-- shapes, an admin publishes them or goes back; what the map shows is set in the console.
--
-- * map_setting: append-only. The latest row of a state and code is its value now; no row
--   means the default in pap/api/maps/config.py.
-- * map_upload: one checked GeoJSON file (or one place's shape) with the source it cites.
-- * map_upload_item: each shape of it, the place it matched and what the check found. A shape
--   waits here: the projector shows a place's newest boundary at once, so it may enter
--   `boundary` only when an admin publishes the upload.
-- * map_upload_event: append-only. The latest event says whether the upload is public
--   (published) or taken back; no event means it waits.
--
-- The public login reads the shapes, the PIN links and the settings (never their reasons or
-- who changed them). The upload tables stay private.

-- ------------------------------------------------------------------ settings
CREATE TABLE map_setting (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    state_code text NOT NULL,
    code text NOT NULL,
    value jsonb NOT NULL,
    reason jsonb NOT NULL,
    CONSTRAINT map_setting_pkey PRIMARY KEY (id),
    CONSTRAINT map_setting_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT map_setting_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT map_setting_code_check CHECK (code IN (
        'enabled', 'levels', 'background', 'use_location', 'pin_search', 'start_place', 'notice')),
    CONSTRAINT map_setting_reason_check CHECK (jsonb_typeof(reason) = 'object')
);
COMMENT ON TABLE map_setting IS
    'Append-only. Each change an admin made to a state''s public map; the latest row of a code is its value now.';
CREATE INDEX map_setting_latest_idx ON map_setting (state_code, code, id DESC);
CREATE INDEX map_setting_created_by_idx ON map_setting (created_by);
CREATE TRIGGER map_setting_append_only BEFORE UPDATE OR DELETE ON map_setting
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- ------------------------------------------------------------------ uploads
CREATE TABLE map_upload (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    state_code text NOT NULL,
    level_code text NOT NULL,
    version_key text NOT NULL,
    version_on date,
    is_provisional boolean NOT NULL,
    source_record_id uuid NOT NULL,
    source_kind_code text NOT NULL,
    source_locator jsonb NOT NULL,
    file_name text NOT NULL,
    file_sha256 bytea NOT NULL,
    reason jsonb NOT NULL,
    problems jsonb NOT NULL DEFAULT '[]'::jsonb,
    CONSTRAINT map_upload_pkey PRIMARY KEY (id),
    CONSTRAINT map_upload_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT map_upload_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT map_upload_source_record_id_fkey FOREIGN KEY (source_record_id) REFERENCES entity(id),
    CONSTRAINT map_upload_level_code_check CHECK (level_code IN (
        'district', 'pc', 'ac', 'local_body', 'ward')),
    CONSTRAINT map_upload_file_sha256_check CHECK (octet_length(file_sha256) = 32),
    CONSTRAINT map_upload_problems_check CHECK (jsonb_typeof(problems) = 'array')
);
COMMENT ON TABLE map_upload IS
    'Private. One checked file of place shapes, waiting for an admin or published. Never changed.';
CREATE INDEX map_upload_state_code_idx ON map_upload (state_code, id DESC);
CREATE INDEX map_upload_created_by_idx ON map_upload (created_by);
CREATE INDEX map_upload_source_record_id_idx ON map_upload (source_record_id);
CREATE TRIGGER map_upload_append_only BEFORE UPDATE OR DELETE ON map_upload
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

CREATE TABLE map_upload_item (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    upload_id uuid NOT NULL,
    row_number integer NOT NULL,
    label text NOT NULL,
    place_id uuid,
    outcome_code text NOT NULL,
    geometry geometry(MultiPolygon,4326),
    geometry_sha256 bytea,
    seen_boundary_id uuid,
    boundary_id uuid,
    CONSTRAINT map_upload_item_pkey PRIMARY KEY (id),
    CONSTRAINT map_upload_item_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT map_upload_item_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    -- Checked at commit: the shapes are checked first, then the upload is written once, whole.
    CONSTRAINT map_upload_item_upload_id_fkey FOREIGN KEY (upload_id) REFERENCES map_upload(id)
        DEFERRABLE INITIALLY DEFERRED,
    CONSTRAINT map_upload_item_place_id_fkey FOREIGN KEY (place_id) REFERENCES entity(id),
    CONSTRAINT map_upload_item_seen_boundary_id_fkey
        FOREIGN KEY (seen_boundary_id) REFERENCES entity(id),
    CONSTRAINT map_upload_item_boundary_id_fkey FOREIGN KEY (boundary_id) REFERENCES entity(id),
    CONSTRAINT map_upload_item_row_key UNIQUE (upload_id, row_number),
    CONSTRAINT map_upload_item_outcome_code_check CHECK (outcome_code IN (
        'ready', 'same', 'refused')),
    CONSTRAINT map_upload_item_ready_check CHECK (outcome_code = 'refused' OR (
        place_id IS NOT NULL AND geometry IS NOT NULL AND geometry_sha256 IS NOT NULL)),
    CONSTRAINT map_upload_item_geometry_check CHECK (
        outcome_code = 'refused' OR ST_IsValid(geometry))
);
COMMENT ON TABLE map_upload_item IS
    'Private. One shape of an upload: the place it matched, the boundary shown when it was checked, and the boundary it became when published.';
CREATE UNIQUE INDEX map_upload_item_place_key ON map_upload_item (upload_id, place_id)
    WHERE outcome_code <> 'refused';
CREATE INDEX map_upload_item_place_id_idx ON map_upload_item (place_id);
CREATE INDEX map_upload_item_seen_boundary_id_idx ON map_upload_item (seen_boundary_id);
CREATE INDEX map_upload_item_boundary_id_idx ON map_upload_item (boundary_id);
CREATE INDEX map_upload_item_geometry_idx ON map_upload_item USING gist (geometry);
CREATE TRIGGER map_upload_item_audit BEFORE UPDATE ON map_upload_item
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

CREATE TABLE map_upload_event (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    upload_id uuid NOT NULL,
    event_code text NOT NULL,
    reason jsonb NOT NULL,
    CONSTRAINT map_upload_event_pkey PRIMARY KEY (id),
    CONSTRAINT map_upload_event_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT map_upload_event_upload_id_fkey FOREIGN KEY (upload_id) REFERENCES map_upload(id),
    CONSTRAINT map_upload_event_event_code_check CHECK (event_code IN ('published', 'taken_back'))
);
COMMENT ON TABLE map_upload_event IS
    'Private, append-only. An admin published an upload or took it back; the latest event is its state.';
CREATE INDEX map_upload_event_upload_id_idx ON map_upload_event (upload_id, id DESC);
CREATE INDEX map_upload_event_created_by_idx ON map_upload_event (created_by);
CREATE TRIGGER map_upload_event_append_only BEFORE UPDATE OR DELETE ON map_upload_event
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- ------------------------------------------------------------------ public read access
GRANT SELECT (id, state_code, code, value) ON map_setting TO pap_read;
GRANT SELECT ON boundary, pin_code_ward TO pap_read;
