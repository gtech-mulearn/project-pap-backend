-- Rollback 0020: no staff sign-in (the staff API then has no way to sign anyone in).
-- Drops every password, session and sign-in event, and the usernames.
DROP TABLE IF EXISTS auth_event;
DROP TABLE IF EXISTS user_session;
DROP FUNCTION IF EXISTS pap_session_close_only();
DROP TABLE IF EXISTS user_credential;
DROP FUNCTION IF EXISTS pap_check_credential_user();
ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_username_human_check;
ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_username_check;
ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_username_key;
ALTER TABLE "user" DROP COLUMN IF EXISTS username;
COMMENT ON TABLE "user" IS
    'Private. One person or service account that signs in to the backend or writes rows. No email (only email_sha256, a one-way hash), phone or password.';
