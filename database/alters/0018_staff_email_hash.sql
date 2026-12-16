-- 0018: a one-way hash of each staff member's sign-in email (16 Dec 2026).
--
-- The collection sheet now has "Verified?", "Verified by" (the checker's email) and "Verified
-- at" on every data tab. When a ticked row is uploaded, the loader hashes the "Verified by"
-- email and looks for an active human account with that hash that holds the checker role;
-- it then records a 'verified' event on the row's claims in that checker's name. Rows with
-- no tick, or ticked by someone who is not a checker, stay unverified and go to the console.
--
-- Only the hash is stored, never the email: lower-case hex SHA-256 of the trimmed,
-- lower-cased address (pap/util/emails.py). The plain email stays in the private sheet.
-- `python manage.py staff_email_hash <email>` prints the value to store, so the address
-- never reaches the database or its logs. A hash can be confirmed by someone who already
-- has a guess for the address; it cannot be turned back into one.
--
-- Service accounts never carry one (they do not verify).

ALTER TABLE "user" ADD COLUMN email_sha256 text;
ALTER TABLE "user" ADD CONSTRAINT user_email_sha256_check
    CHECK (email_sha256 ~ '^[0-9a-f]{64}$');
ALTER TABLE "user" ADD CONSTRAINT user_email_sha256_human_check
    CHECK (email_sha256 IS NULL OR account_kind_code = 'human');
CREATE UNIQUE INDEX user_email_sha256_key ON "user" (email_sha256) WHERE email_sha256 IS NOT NULL;

COMMENT ON COLUMN "user".email_sha256 IS
    'Lower-case hex SHA-256 of the trimmed, lower-cased sign-in email (never the email). Matches "Verified by" in the collection sheet to a checker. Human accounts only.';
COMMENT ON TABLE "user" IS
    'Private. One person or service account that signs in to the backend or writes rows. No email (only email_sha256, a one-way hash), phone or password.';
