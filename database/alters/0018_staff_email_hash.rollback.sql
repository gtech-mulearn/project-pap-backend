-- Rollback 0018: drop the staff email hash (sheet verification then matches no checker).
DROP INDEX IF EXISTS user_email_sha256_key;
ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_email_sha256_human_check;
ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_email_sha256_check;
ALTER TABLE "user" DROP COLUMN email_sha256;
COMMENT ON TABLE "user" IS
    'Private. One person or service account that signs in to the backend or writes rows. No email, phone or password.';
