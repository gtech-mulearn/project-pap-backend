-- 0021: roles inside a party, created once and shared (20 Dec 2026; notes A21, D17, D18).
--
-- Until now a party position held the party, the person and the role as free text, so the
-- console had no list of roles to pick from. A party role ("CPI(M) · State Secretary") is now
-- a record of its own, made on the party's Edit form; a person's party position points to it,
-- the way an office term points to a post.
--
-- * party_role: one row per role in a party. Its descriptive facts (name in English and
--   Malayalam, level: national, state, district, block, local) are claims, like every fact.
--   The ID is the party plus a role key, minted by the staff API (pap/staff/creators.py).
-- * party_position.party_role_id: the role a position holds. Optional, so positions loaded
--   before this alter keep working; the staff API asks for it on new positions. Moving the
--   existing positions onto roles is a separate one-time update, run only when the owner asks.

CREATE TABLE party_role (
    id uuid NOT NULL,
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    state_code text NOT NULL,
    party_id uuid NOT NULL,
    role_key text NOT NULL,
    CONSTRAINT party_role_pkey PRIMARY KEY (id),
    CONSTRAINT party_role_id_fkey FOREIGN KEY (id) REFERENCES entity(id),
    CONSTRAINT party_role_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT party_role_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT party_role_state_code_fkey FOREIGN KEY (state_code) REFERENCES state(state_code),
    CONSTRAINT party_role_party_id_fkey FOREIGN KEY (party_id) REFERENCES entity(id),
    CONSTRAINT party_role_key_check CHECK (role_key ~ '^[a-z0-9][a-z0-9-]*$'),
    CONSTRAINT party_role_key UNIQUE (state_code, party_id, role_key)
);
COMMENT ON TABLE party_role IS
    'A role inside a party (KPCC President, State Secretary), shared by everyone who holds it. '
    'Names and level are claims.';
CREATE INDEX party_role_party_id_idx ON party_role (party_id);
CREATE TRIGGER party_role_audit BEFORE UPDATE ON party_role
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();
CREATE TRIGGER party_role_own_entity BEFORE INSERT OR UPDATE ON party_role
    FOR EACH ROW EXECUTE FUNCTION pap_check_own_entity('party_role', 'state_code');
CREATE TRIGGER party_role_entity_types BEFORE INSERT OR UPDATE ON party_role
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('party_id', 'party');

ALTER TABLE party_position
    ADD COLUMN party_role_id uuid,
    ADD CONSTRAINT party_position_party_role_id_fkey
        FOREIGN KEY (party_role_id) REFERENCES entity(id);
CREATE INDEX party_position_party_role_id_idx ON party_position (party_role_id);
DROP TRIGGER party_position_entity_types ON party_position;
CREATE TRIGGER party_position_entity_types BEFORE INSERT OR UPDATE ON party_position
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types(
        'party_id', 'party', 'person_id', 'person', 'party_role_id', 'party_role');
