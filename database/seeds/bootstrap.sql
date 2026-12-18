-- Bootstrap rows every environment needs before anything else can be written.
-- Run once after loading dev.sql or prod.sql (or after apply.py on a fresh database).
-- Safe to re-run: every insert skips rows that already exist.
--
-- What it creates:
--   - the service accounts that automated writers use as created_by (system first);
--   - the application roles (db_models.md, "roles");
--   - the national row (in) and Kerala (kl) in the registry and the state table;
--   - the LIST partitions for in and kl of every partitioned table;
--   - the five local government tier codes.
-- Labels are English only. Malayalam labels need native review before they are added.

BEGIN;

DO $$
DECLARE
    sys uuid;
BEGIN
    SELECT id INTO sys FROM "user" WHERE service_key = 'system';
    IF sys IS NULL THEN
        sys := pap_uuidv7();
        -- The bootstrap account creates itself.
        INSERT INTO "user" (id, created_by, account_kind_code, service_key, display_name)
        VALUES (sys, sys, 'service', 'system', 'System bootstrap');
    END IF;
    PERFORM set_config('pap.user_id', sys::text, true);
END
$$;

INSERT INTO "user" (account_kind_code, service_key, display_name)
VALUES ('service', 'importer', 'Importer'),
       ('service', 'publisher', 'Publisher'),
       ('service', 'adapter_runner', 'Adapter runner'),
       ('service', 'report_intake', 'Report intake'),
       ('service', 'extraction', 'Extraction'),
       -- Edits made through the staff edit API while staff sign-in does not exist
       -- (pap/staff/actor.py); later edits are recorded as the signed-in person.
       ('service', 'staff_console', 'Staff console (no sign-in)')
ON CONFLICT (service_key) DO NOTHING;

-- Collectors only fill the research workbook; they have no platform login, so there is no
-- collector role. Readers are the public: no login, no role. Whoever holds a role may do what
-- that role is for; the database does not compare the checker with the extractor.
INSERT INTO roles (code, label, description, requires_mfa, is_service_role)
VALUES ('admin', '{"en": "Admin"}', '{"en": "Manages users, roles and settings."}', true, false),
       ('editor', '{"en": "Editor"}', '{"en": "Edits details by adding a correcting claim that supersedes the old one. Cannot set a status."}', true, false),
       ('checker', '{"en": "Checker"}', '{"en": "Sees what the extractor loaded and verifies each claim with one click."}', false, false),
       ('extractor', '{"en": "Extractor"}', '{"en": "Loads the research workbook into the platform through the adapters."}', false, false),
       ('importer', '{"en": "Importer"}', '{"en": "Service role: matches identities and writes claims."}', false, true),
       ('publisher', '{"en": "Publisher"}', '{"en": "Service role: rebuilds projections and the outbox."}', false, true),
       ('adapter_runner', '{"en": "Adapter runner"}', '{"en": "Service role: runs fetchers and file adapters."}', false, true)
ON CONFLICT (code) DO UPDATE SET description = EXCLUDED.description
    WHERE roles.description IS DISTINCT FROM EXCLUDED.description;

-- Retire the collector role from databases bootstrapped before the redesign. Refuses (by
-- foreign key) if anyone still holds it: revoke and delete those grants first.
DELETE FROM roles WHERE code = 'collector';

-- States: registry row first; entity.state_code -> state is checked at commit.
INSERT INTO entity (public_id, entity_type_code, state_code)
VALUES ('ocd-division/country:in', 'state', 'in'),
       ('ocd-division/country:in/state:kl', 'state', 'kl')
ON CONFLICT (public_id) DO NOTHING;

INSERT INTO state (id, state_code)
SELECT e.id, e.state_code
  FROM entity e
 WHERE e.public_id IN ('ocd-division/country:in', 'ocd-division/country:in/state:kl')
ON CONFLICT (state_code) DO NOTHING;

SELECT pap_create_state_partition('in');
SELECT pap_create_state_partition('kl');

INSERT INTO local_body_type (code, label)
VALUES ('gp', '{"en": "Grama panchayat"}'),
       ('bp', '{"en": "Block panchayat"}'),
       ('dp', '{"en": "District panchayat"}'),
       ('mty', '{"en": "Municipality"}'),
       ('mcorp', '{"en": "Municipal corporation"}')
ON CONFLICT (code) DO NOTHING;

COMMIT;
