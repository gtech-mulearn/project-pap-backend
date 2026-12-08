-- 0002: foundation for every later table (db_models.md, "Standard columns", "Users and access").
-- - pap_uuidv7(): UUIDv7 ids on PostgreSQL 16 (18 adds a built-in uuidv7()).
-- - pap_current_user_id(): the acting user from SET LOCAL pap.user_id = '<user uuid>'.
--   created_by defaults to it; the audit trigger uses it for updated_by. Every connection
--   that writes, including the database manager's GUI session, sets it first.
-- - Trigger functions: audit columns, append-only tables, registry type checks, frozen columns.
-- - pap_create_state_partition(code): creates the LIST partition of every partitioned table.
-- - schema_history gets the standard columns: id PK, applied_at -> created_at,
--   applied_by -> created_by, plus updated_by/updated_at (text: database roles).
-- - user, roles, user_link_role. The state FKs on user_link_role are added in 0003.
-- Bootstrap rows (service accounts, roles, states) are data: database/seeds/bootstrap.sql.

CREATE FUNCTION pap_uuidv7() RETURNS uuid
    LANGUAGE sql VOLATILE PARALLEL SAFE
AS $$
    -- 48-bit Unix time in ms, then the random bits of a v4 UUID with the version set to 7.
    SELECT encode(
        set_bit(
            set_bit(
                overlay(uuid_send(gen_random_uuid())
                        PLACING substring(int8send(floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint) FROM 3)
                        FROM 1 FOR 6),
                52, 1),
            53, 1),
        'hex')::uuid
$$;
COMMENT ON FUNCTION pap_uuidv7() IS 'Time-ordered UUIDv7 for every id column (PostgreSQL 16 has no uuidv7()).';

CREATE FUNCTION pap_current_user_id() RETURNS uuid
    LANGUAGE plpgsql STABLE
AS $$
DECLARE
    v text := current_setting('pap.user_id', true);
BEGIN
    IF v IS NULL OR v = '' THEN
        RAISE EXCEPTION 'pap.user_id is not set: run SET LOCAL pap.user_id = ''<user id>'' before writing'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN v::uuid;
END
$$;
COMMENT ON FUNCTION pap_current_user_id() IS 'Acting user (person or service account) from the pap.user_id session setting.';

CREATE FUNCTION pap_audit_update() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    NEW.id := OLD.id;
    NEW.created_by := OLD.created_by;
    NEW.created_at := OLD.created_at;
    NEW.updated_at := now();
    NEW.updated_by := pap_current_user_id();
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_audit_update() IS 'BEFORE UPDATE: keeps id and created_*, sets updated_at and updated_by.';

CREATE FUNCTION pap_reject_change() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$;
COMMENT ON FUNCTION pap_reject_change() IS 'BEFORE UPDATE OR DELETE on append-only tables.';

CREATE FUNCTION pap_reject_column_change() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    i integer;
    o jsonb := to_jsonb(OLD);
    n jsonb := to_jsonb(NEW);
BEGIN
    FOR i IN 0 .. TG_NARGS - 1 LOOP
        IF o -> TG_ARGV[i] IS DISTINCT FROM n -> TG_ARGV[i] THEN
            RAISE EXCEPTION '%.% cannot change once written', TG_TABLE_NAME, TG_ARGV[i]
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END LOOP;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_reject_column_change() IS 'BEFORE UPDATE: refuses changes to the columns named in the trigger arguments.';

CREATE FUNCTION pap_check_own_entity() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    e record;
BEGIN
    SELECT entity_type_code, state_code INTO e FROM entity WHERE id = NEW.id;
    IF NOT FOUND OR e.entity_type_code <> TG_ARGV[0] THEN
        RAISE EXCEPTION '%.id must be an entity of type % (got %)', TG_TABLE_NAME, TG_ARGV[0],
            coalesce(e.entity_type_code, 'no entity row')
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF TG_NARGS > 1 AND e.state_code IS DISTINCT FROM to_jsonb(NEW) ->> TG_ARGV[1] THEN
        RAISE EXCEPTION '%.% must equal the registry state_code %', TG_TABLE_NAME, TG_ARGV[1], e.state_code
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_own_entity() IS 'Subtype tables: the row''s id is a registry entity of this type and routing key.';

CREATE FUNCTION pap_check_entity_types() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    i integer := 0;
    r jsonb := to_jsonb(NEW);
    v uuid;
    got text;
BEGIN
    WHILE i < TG_NARGS LOOP
        v := (r ->> TG_ARGV[i])::uuid;
        IF v IS NOT NULL THEN
            SELECT entity_type_code INTO got FROM entity WHERE id = v;
            IF got IS NULL OR NOT got = ANY (string_to_array(TG_ARGV[i + 1], ',')) THEN
                RAISE EXCEPTION '%.% must reference an entity of type % (got %)',
                    TG_TABLE_NAME, TG_ARGV[i], TG_ARGV[i + 1], coalesce(got, 'none')
                    USING ERRCODE = 'foreign_key_violation';
            END IF;
        END IF;
        i := i + 2;
    END LOOP;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_entity_types() IS 'Typed registry links: argument pairs (column, comma-separated entity types).';

CREATE FUNCTION pap_create_state_partition(p_state text) RETURNS integer
    LANGUAGE plpgsql
AS $$
DECLARE
    r record;
    made integer := 0;
BEGIN
    IF p_state !~ '^[a-z]{2}$' THEN
        RAISE EXCEPTION 'state code must be two lowercase letters, got %', p_state;
    END IF;
    FOR r IN
        SELECT c.relname
          FROM pg_partitioned_table pt
          JOIN pg_class c ON c.oid = pt.partrelid
          JOIN pg_namespace ns ON ns.oid = c.relnamespace
         WHERE ns.nspname = 'public' AND NOT c.relispartition
         ORDER BY c.relname
    LOOP
        IF to_regclass(format('public.%I', r.relname || '_' || p_state)) IS NULL THEN
            EXECUTE format('CREATE TABLE public.%I PARTITION OF public.%I FOR VALUES IN (%L)',
                           r.relname || '_' || p_state, r.relname, p_state);
            made := made + 1;
        END IF;
    END LOOP;
    RETURN made;
END
$$;
COMMENT ON FUNCTION pap_create_state_partition(text) IS
    'Creates <table>_<state> for every partitioned table that lacks it. Run once per new state; alters that add partitioned tables run it for existing states.';

-- schema_history: standard columns. Recreated so id comes first; rows are copied.
CREATE TABLE schema_history_next (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    version char(4) NOT NULL,
    name text NOT NULL,
    checksum char(64) NOT NULL,
    created_by text NOT NULL DEFAULT CURRENT_USER,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by text,
    updated_at timestamptz
);
INSERT INTO schema_history_next (version, name, checksum, created_by, created_at)
SELECT version, name, checksum, applied_by, applied_at FROM schema_history ORDER BY version;
DROP TABLE schema_history;
ALTER TABLE schema_history_next RENAME TO schema_history;
ALTER TABLE schema_history ADD CONSTRAINT schema_history_pkey PRIMARY KEY (id);
ALTER TABLE schema_history ADD CONSTRAINT schema_history_version_key UNIQUE (version);
-- Same comment text as the tools' HISTORY_DDL, which re-applies it on every apply.py run.
COMMENT ON TABLE schema_history IS
    'One row per applied database/alters file. Updated with the alter in the same transaction.';

-- user
CREATE TABLE "user" (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    account_kind_code text NOT NULL,
    service_key text,
    auth_issuer text,
    auth_subject text,
    display_name text NOT NULL,
    public_credit_name jsonb,
    is_active boolean DEFAULT true NOT NULL,
    last_sign_in_at timestamptz,
    deactivated_at timestamptz,
    CONSTRAINT user_pkey PRIMARY KEY (id),
    CONSTRAINT user_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT user_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT user_service_key_key UNIQUE (service_key),
    CONSTRAINT user_key UNIQUE (auth_issuer, auth_subject),
    CONSTRAINT user_account_kind_code_check CHECK (account_kind_code IN ('human', 'service')),
    CONSTRAINT user_service_key_check CHECK (service_key ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT user_check1 CHECK ((account_kind_code = 'service' AND service_key IS NOT NULL AND auth_issuer IS NULL AND auth_subject IS NULL) OR (account_kind_code = 'human' AND service_key IS NULL AND auth_issuer IS NOT NULL AND auth_subject IS NOT NULL))
);
COMMENT ON TABLE "user" IS 'Private. One person or service account that signs in to the backend or writes rows. No email, phone or password.';
CREATE TRIGGER user_audit BEFORE UPDATE ON "user"
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- roles
CREATE TABLE roles (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    code text NOT NULL,
    label jsonb NOT NULL,
    description jsonb,
    requires_mfa boolean DEFAULT false NOT NULL,
    is_service_role boolean DEFAULT false NOT NULL,
    CONSTRAINT roles_pkey PRIMARY KEY (id),
    CONSTRAINT roles_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT roles_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT roles_code_key UNIQUE (code),
    CONSTRAINT roles_code_check CHECK (code ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE roles IS 'Application roles. The permission matrix lives in the service code and its tests.';
CREATE TRIGGER roles_audit BEFORE UPDATE ON roles
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- user_link_role
CREATE TABLE user_link_role (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    user_id uuid NOT NULL,
    role_id uuid NOT NULL,
    state_code text,
    district_id uuid,
    starts_at timestamptz DEFAULT now() NOT NULL,
    expires_at timestamptz,
    revoked_at timestamptz,
    revoked_by uuid,
    grant_reason jsonb,
    CONSTRAINT user_link_role_pkey PRIMARY KEY (id),
    CONSTRAINT user_link_role_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT user_link_role_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT user_link_role_user_id_fkey FOREIGN KEY (user_id) REFERENCES "user"(id),
    CONSTRAINT user_link_role_role_id_fkey FOREIGN KEY (role_id) REFERENCES roles(id),
    CONSTRAINT user_link_role_revoked_by_fkey FOREIGN KEY (revoked_by) REFERENCES "user"(id),
    CONSTRAINT user_link_role_check1 CHECK ((revoked_at IS NULL) = (revoked_by IS NULL)),
    CONSTRAINT user_link_role_check2 CHECK (expires_at IS NULL OR expires_at > starts_at),
    CONSTRAINT user_link_role_check3 CHECK (district_id IS NULL OR state_code IS NOT NULL)
);
COMMENT ON TABLE user_link_role IS 'One date-bounded role for a user, nationally (admin and service roles only), in a state or in one district.';
CREATE INDEX user_link_role_user_id_idx ON user_link_role (user_id);
CREATE INDEX user_link_role_role_id_idx ON user_link_role (role_id);
CREATE INDEX user_link_role_revoked_by_idx ON user_link_role (revoked_by);
CREATE UNIQUE INDEX user_link_role_active_key ON user_link_role (user_id, role_id, state_code, district_id) NULLS NOT DISTINCT WHERE revoked_at IS NULL;
CREATE TRIGGER user_link_role_audit BEFORE UPDATE ON user_link_role
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

CREATE FUNCTION pap_check_user_role() RETURNS trigger
    LANGUAGE plpgsql
AS $$
DECLARE
    kind text;
    r record;
BEGIN
    SELECT account_kind_code INTO kind FROM "user" WHERE id = NEW.user_id;
    SELECT code, is_service_role INTO r FROM roles WHERE id = NEW.role_id;
    IF (kind = 'service') IS DISTINCT FROM r.is_service_role THEN
        RAISE EXCEPTION 'role % cannot be held by a % account', r.code, kind
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.state_code IS NULL AND NOT (r.is_service_role OR r.code = 'admin') THEN
        RAISE EXCEPTION 'role % needs a state scope; only admin and service roles are national', r.code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_user_role() IS 'Service accounts hold service roles only; only admin and service roles may be national.';
CREATE TRIGGER user_link_role_kind BEFORE INSERT OR UPDATE ON user_link_role
    FOR EACH ROW EXECUTE FUNCTION pap_check_user_role();
