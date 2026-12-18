-- 0020: staff sign-in (18 Dec 2026).
--
-- Staff sign in to the backend with a username (or their email) and a password, and get
-- short-lived JSON Web Tokens (djangorestframework-simplejwt; owner decision, 18 Dec 2026,
-- replacing the planned outside `auth-pap` service). There is no sign-up: the database
-- manager creates the first admin (`python manage.py create_admin`), and admins create every
-- other account and grant its roles (user_link_role, unchanged).
--
-- * "user".username: the sign-in name, lower case. Human accounts only. The email is still
--   kept only as email_sha256 (alter 0018): sign-in hashes the address typed and compares.
--   Accounts made by the platform use auth_issuer 'pap' and auth_subject = their own id, so
--   user_check1 holds unchanged.
-- * user_credential: one row per human account that can sign in: the password hash (Argon2id,
--   Django's hasher format), the failed-attempt counter and lock, and the authenticator-app
--   (TOTP) secret, encrypted by the application with a key the database never sees, with
--   its one-time recovery codes (hashes only).
-- * user_session: one row per sign-in. Every access token names its session, and every
--   request checks the session is still open, so signing out, a password change, an admin
--   reset or a deactivation ends access at once. The refresh token rotates on each use; a
--   rotated token used again closes the whole session (it was copied).
-- * auth_event: append-only log of sign-ins, failures, locks, password and 2FA changes, and
--   account and role changes made through the API. No IP address, browser or email.
--
-- None of these is granted to pap_read or report_intake: only the staff process's login
-- (the database owner on hosted databases) reads them.

-- ------------------------------------------------------------------ "user".username
ALTER TABLE "user" ADD COLUMN username text;
ALTER TABLE "user" ADD CONSTRAINT user_username_key UNIQUE (username);
ALTER TABLE "user" ADD CONSTRAINT user_username_check
    CHECK (username ~ '^[a-z][a-z0-9._-]{2,31}$');
ALTER TABLE "user" ADD CONSTRAINT user_username_human_check
    CHECK (username IS NULL OR account_kind_code = 'human');

COMMENT ON COLUMN "user".username IS
    'Sign-in name, lower case (3 to 32 of a-z 0-9 . _ -, starting with a letter). Human accounts only. Never shown publicly.';
COMMENT ON TABLE "user" IS
    'Private. One person or service account that signs in to the backend or writes rows. No email (only email_sha256, a one-way hash) and no phone. Passwords live in user_credential.';

-- ------------------------------------------------------------------ user_credential
CREATE TABLE user_credential (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    user_id uuid NOT NULL,
    password_hash text NOT NULL,
    password_changed_at timestamptz NOT NULL DEFAULT now(),
    must_change_password boolean NOT NULL DEFAULT true,
    failed_attempts integer NOT NULL DEFAULT 0,
    locked_until timestamptz,
    totp_secret_enc text,
    totp_confirmed_at timestamptz,
    totp_last_step bigint,
    recovery_code_hashes text[] NOT NULL DEFAULT '{}',
    CONSTRAINT user_credential_pkey PRIMARY KEY (id),
    CONSTRAINT user_credential_user_id_key UNIQUE (user_id),
    CONSTRAINT user_credential_user_id_fkey FOREIGN KEY (user_id) REFERENCES "user"(id),
    CONSTRAINT user_credential_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT user_credential_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT user_credential_password_hash_check CHECK (password_hash ~ '^[a-z0-9_]+\$'),
    CONSTRAINT user_credential_failed_attempts_check CHECK (failed_attempts >= 0),
    CONSTRAINT user_credential_totp_check
        CHECK (totp_confirmed_at IS NULL OR totp_secret_enc IS NOT NULL)
);
COMMENT ON TABLE user_credential IS
    'Private. Sign-in secrets of one human account: password hash, lock, encrypted TOTP secret, recovery code hashes. Never granted to pap_read.';
COMMENT ON COLUMN user_credential.password_hash IS
    'Django password hasher string (argon2$argon2id$...). Never the password.';
COMMENT ON COLUMN user_credential.must_change_password IS
    'True after an admin sets the password: the person must choose their own before doing anything else.';
COMMENT ON COLUMN user_credential.totp_secret_enc IS
    'Authenticator-app secret, encrypted by the application (Fernet, key PAP_MFA_KEY). Set at enrolment; 2FA is on once totp_confirmed_at is set.';
COMMENT ON COLUMN user_credential.totp_last_step IS
    'The last 30-second TOTP step accepted: a code is never accepted twice.';
COMMENT ON COLUMN user_credential.recovery_code_hashes IS
    'SHA-256 hashes of the unused one-time recovery codes. A used code is removed.';
CREATE TRIGGER user_credential_audit BEFORE UPDATE ON user_credential
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

CREATE FUNCTION pap_check_credential_user() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM "user" WHERE id = NEW.user_id AND account_kind_code = 'human'
    ) THEN
        RAISE EXCEPTION 'user %: only human accounts sign in with a password', NEW.user_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_credential_user() IS
    'BEFORE INSERT OR UPDATE OF user_id on user_credential: service accounts never get a password.';
CREATE TRIGGER user_credential_human BEFORE INSERT OR UPDATE OF user_id ON user_credential
    FOR EACH ROW EXECUTE FUNCTION pap_check_credential_user();

-- ------------------------------------------------------------------ user_session
CREATE TABLE user_session (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_at timestamptz NOT NULL DEFAULT now(),
    user_id uuid NOT NULL,
    refresh_jti text NOT NULL,
    mfa_passed boolean NOT NULL DEFAULT false,
    expires_at timestamptz NOT NULL,
    last_refreshed_at timestamptz,
    revoked_at timestamptz,
    revoke_reason text,
    CONSTRAINT user_session_pkey PRIMARY KEY (id),
    CONSTRAINT user_session_user_id_fkey FOREIGN KEY (user_id) REFERENCES "user"(id),
    CONSTRAINT user_session_expires_check CHECK (expires_at > created_at),
    CONSTRAINT user_session_revoked_check CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL)),
    CONSTRAINT user_session_revoke_reason_check CHECK (revoke_reason IN (
        'signed_out', 'refresh_reused', 'password_changed', 'password_reset_by_admin',
        'mfa_reset_by_admin', 'deactivated', 'signed_out_everywhere'))
);
COMMENT ON TABLE user_session IS
    'Private. One staff sign-in. Access tokens name it (sid) and are refused once it is revoked or expired. refresh_jti is the only refresh token that may be used next.';
CREATE INDEX user_session_user_id_open_idx ON user_session (user_id) WHERE revoked_at IS NULL;

CREATE FUNCTION pap_session_close_only() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'user_session %: a closed session never reopens', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (NEW.id, NEW.created_at, NEW.user_id, NEW.expires_at)
        IS DISTINCT FROM (OLD.id, OLD.created_at, OLD.user_id, OLD.expires_at) THEN
        RAISE EXCEPTION 'user_session %: only rotation, 2FA and closing may change a session', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_session_close_only() IS
    'BEFORE UPDATE on user_session: a session may rotate its refresh token, pass 2FA and close once; it never reopens or moves to another account.';
CREATE TRIGGER user_session_close_only BEFORE UPDATE ON user_session
    FOR EACH ROW EXECUTE FUNCTION pap_session_close_only();
CREATE TRIGGER user_session_no_delete BEFORE DELETE ON user_session
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- ------------------------------------------------------------------ auth_event
CREATE TABLE auth_event (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_at timestamptz NOT NULL DEFAULT now(),
    event_code text NOT NULL,
    user_id uuid,
    actor_id uuid,
    details jsonb,
    CONSTRAINT auth_event_pkey PRIMARY KEY (id),
    CONSTRAINT auth_event_user_id_fkey FOREIGN KEY (user_id) REFERENCES "user"(id),
    CONSTRAINT auth_event_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES "user"(id),
    CONSTRAINT auth_event_event_code_check CHECK (event_code IN (
        'sign_in_ok', 'sign_in_failed', 'locked', 'mfa_failed', 'recovery_code_used',
        'signed_out', 'refresh_reused', 'password_changed', 'password_reset_by_admin',
        'mfa_enrolled', 'mfa_reset_by_admin', 'user_created', 'user_updated',
        'user_deactivated', 'user_reactivated', 'role_granted', 'role_revoked'))
);
COMMENT ON TABLE auth_event IS
    'Private, append-only. Sign-in and account events. user_id is the account concerned (empty for a sign-in with an unknown name); actor_id is who acted (empty when nobody was signed in). No IP address, browser or email is kept.';
CREATE INDEX auth_event_user_id_idx ON auth_event (user_id, created_at);
CREATE INDEX auth_event_actor_id_idx ON auth_event (actor_id);
CREATE TRIGGER auth_event_append_only BEFORE UPDATE OR DELETE ON auth_event
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();
