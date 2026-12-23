-- 0025: ratings of public works, private reader messages and staff replies (23 Dec 2026).
--
-- Owner decisions, 23 Dec 2026: a reader proves an email address (and a phone number, when that
-- switch is on) with a one-time code, then rates a public work from 1 to 10 or sends a private
-- message (a comment, an error report or a right of reply). Staff answer by email. Admins turn
-- each part on or off in the console. Anonymous reports end.
--
-- * reader: one verified member of the public. The email is encrypted by the application; the
--   phone number is never stored. Keyed hashes (the key never reaches the database) find an
--   account again and stop one address or phone from opening two.
-- * reader_challenge: a one-time code that was sent. Only a keyed hash of the code is kept.
-- * reader_session: a reader's sign-in. Only the hash of the token is kept.
-- * work_rating: one score per reader and work. An opinion, kept apart from the record: it is
--   not a claim, has no source, and no status, total or export reads it. The average is
--   calculated on each read (rule 5). It replaces the citizen_rating draft of db_models.md.
-- * feature_switch: append-only. The latest row of a code is its state now; no row means the
--   default in pap/reader/switches.py.
-- * report_reply: what staff answered, and whether the email went out.
--
-- The writes use a new login, reader_intake. The public read login sees scores without who gave
-- them, and nothing else. report_intake (alter 0012) loses its access: anonymous intake ends.

-- ------------------------------------------------------------------ reader
CREATE TABLE reader (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_at timestamptz NOT NULL DEFAULT now(),
    email_enc text,
    email_hmac text,
    phone_hmac text,
    lang text NOT NULL DEFAULT 'en',
    consent_version text NOT NULL,
    consented_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz NOT NULL DEFAULT now(),
    blocked_at timestamptz,
    blocked_by uuid,
    erased_at timestamptz,
    CONSTRAINT reader_pkey PRIMARY KEY (id),
    CONSTRAINT reader_email_hmac_key UNIQUE (email_hmac),
    CONSTRAINT reader_phone_hmac_key UNIQUE (phone_hmac),
    CONSTRAINT reader_blocked_by_fkey FOREIGN KEY (blocked_by) REFERENCES "user"(id),
    CONSTRAINT reader_blocked_check CHECK ((blocked_at IS NULL) = (blocked_by IS NULL)),
    CONSTRAINT reader_hmac_check CHECK (
        email_hmac ~ '^[0-9a-f]{64}$' AND phone_hmac ~ '^[0-9a-f]{64}$'),
    CONSTRAINT reader_contact_check CHECK (
        erased_at IS NOT NULL OR email_hmac IS NOT NULL OR phone_hmac IS NOT NULL),
    CONSTRAINT reader_email_check CHECK (email_enc IS NULL OR email_hmac IS NOT NULL),
    CONSTRAINT reader_erased_check CHECK (erased_at IS NULL OR email_enc IS NULL)
);
COMMENT ON TABLE reader IS
    'Private. One member of the public who proved an email or phone with a one-time code. Never granted to pap_read.';
COMMENT ON COLUMN reader.email_enc IS
    'Email address, encrypted by the application (Fernet, PAP_READER_KEY). Only used to send codes and replies.';
COMMENT ON COLUMN reader.phone_hmac IS
    'Keyed hash of the phone number. The number itself is never stored.';
COMMENT ON COLUMN reader.erased_at IS
    'The reader deleted their details (or did not use them for a year). A blocked reader keeps the hashes, so the block holds.';
CREATE INDEX reader_blocked_by_idx ON reader (blocked_by);
CREATE INDEX reader_last_used_at_idx ON reader (last_used_at) WHERE erased_at IS NULL;

-- ------------------------------------------------------------------ reader_challenge
CREATE TABLE reader_challenge (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_at timestamptz NOT NULL DEFAULT now(),
    channel_code text NOT NULL,
    contact_hmac text NOT NULL,
    email_enc text,
    reader_id uuid,
    lang text NOT NULL,
    consent_version text,
    code_hash text NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    expires_at timestamptz NOT NULL,
    closed_at timestamptz,
    CONSTRAINT reader_challenge_pkey PRIMARY KEY (id),
    CONSTRAINT reader_challenge_reader_id_fkey FOREIGN KEY (reader_id) REFERENCES reader(id),
    CONSTRAINT reader_challenge_channel_code_check CHECK (channel_code IN ('email', 'phone')),
    CONSTRAINT reader_challenge_email_check CHECK ((channel_code = 'email') OR email_enc IS NULL),
    CONSTRAINT reader_challenge_attempts_check CHECK (attempts >= 0),
    CONSTRAINT reader_challenge_expires_check CHECK (expires_at > created_at)
);
COMMENT ON TABLE reader_challenge IS
    'Private. A one-time code sent to an email or phone: keyed hash only, few tries, short life. Rows are deleted after two days.';
COMMENT ON COLUMN reader_challenge.reader_id IS
    'Set when a signed-in reader adds a second contact; empty for a sign-in.';
CREATE INDEX reader_challenge_contact_idx ON reader_challenge (contact_hmac, created_at);
CREATE INDEX reader_challenge_created_at_idx ON reader_challenge (created_at);
CREATE INDEX reader_challenge_reader_id_idx ON reader_challenge (reader_id);

-- ------------------------------------------------------------------ reader_session
CREATE TABLE reader_session (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_at timestamptz NOT NULL DEFAULT now(),
    reader_id uuid NOT NULL,
    token_hash text NOT NULL,
    expires_at timestamptz NOT NULL,
    CONSTRAINT reader_session_pkey PRIMARY KEY (id),
    CONSTRAINT reader_session_reader_id_fkey FOREIGN KEY (reader_id) REFERENCES reader(id),
    CONSTRAINT reader_session_token_hash_key UNIQUE (token_hash),
    CONSTRAINT reader_session_expires_check CHECK (expires_at > created_at)
);
COMMENT ON TABLE reader_session IS
    'Private. One reader sign-in; only the SHA-256 of the token. Signing out deletes the row. Unrelated to staff sessions (user_session).';
CREATE INDEX reader_session_reader_id_idx ON reader_session (reader_id);

-- ------------------------------------------------------------------ work_rating
CREATE TABLE work_rating (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    work_id uuid NOT NULL,
    reader_id uuid NOT NULL,
    score smallint NOT NULL,
    is_counted boolean NOT NULL DEFAULT true,
    CONSTRAINT work_rating_pkey PRIMARY KEY (id),
    CONSTRAINT work_rating_work_id_fkey FOREIGN KEY (work_id) REFERENCES entity(id),
    CONSTRAINT work_rating_reader_id_fkey FOREIGN KEY (reader_id) REFERENCES reader(id),
    CONSTRAINT work_rating_key UNIQUE (reader_id, work_id),
    CONSTRAINT work_rating_score_check CHECK (score BETWEEN 1 AND 10)
);
COMMENT ON TABLE work_rating IS
    'Public opinion, not record data: one reader''s score (1 to 10) of a public work. Never a claim, never part of a status, total or open-data release. Works only: people and parties are never rated.';
COMMENT ON COLUMN work_rating.is_counted IS
    'False while the reader is blocked: the score is left out of the average.';
CREATE INDEX work_rating_work_id_idx ON work_rating (work_id) WHERE is_counted;
CREATE TRIGGER work_rating_entity_types BEFORE INSERT OR UPDATE OF work_id ON work_rating
    FOR EACH ROW EXECUTE FUNCTION pap_check_entity_types('work_id', 'work');

-- ------------------------------------------------------------------ feature_switch
CREATE TABLE feature_switch (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    code text NOT NULL,
    is_on boolean NOT NULL,
    CONSTRAINT feature_switch_pkey PRIMARY KEY (id),
    CONSTRAINT feature_switch_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT feature_switch_code_check CHECK (code IN (
        'email_verification', 'phone_verification', 'ratings', 'comments', 'error_reports',
        'right_of_reply'))
);
COMMENT ON TABLE feature_switch IS
    'Append-only. Each time an admin turned a reader feature on or off; the latest row of a code is its state now.';
CREATE INDEX feature_switch_code_idx ON feature_switch (code, id DESC);
CREATE INDEX feature_switch_created_by_idx ON feature_switch (created_by);
CREATE TRIGGER feature_switch_append_only BEFORE UPDATE OR DELETE ON feature_switch
    FOR EACH ROW EXECUTE FUNCTION pap_reject_change();

-- ------------------------------------------------------------------ report
ALTER TABLE report ADD COLUMN reader_id uuid;
ALTER TABLE report ADD COLUMN sender_role_code text;
ALTER TABLE report ADD CONSTRAINT report_reader_id_fkey
    FOREIGN KEY (reader_id) REFERENCES reader(id);
CREATE INDEX report_reader_id_idx ON report (reader_id);
ALTER TABLE report DROP CONSTRAINT report_report_type_code_check;
ALTER TABLE report ADD CONSTRAINT report_report_type_code_check CHECK (report_type_code IN (
    'correction', 'missing_source', 'record_submission', 'right_of_reply', 'comment'));
ALTER TABLE report DROP CONSTRAINT report_resolution_code_check;
ALTER TABLE report ADD CONSTRAINT report_resolution_code_check CHECK (resolution_code IN (
    'corrected', 'explained', 'answered', 'rejected'));
ALTER TABLE report ADD CONSTRAINT report_sender_role_code_check CHECK (
    sender_role_code IS NULL
    OR (report_type_code = 'right_of_reply'
        AND sender_role_code IN ('representative', 'authorised_person', 'party_office')));
-- A comment is private, so it never ends in a public correction note.
ALTER TABLE report ADD CONSTRAINT report_comment_check CHECK (
    report_type_code <> 'comment' OR resolution_code IS NULL
    OR resolution_code IN ('answered', 'rejected'));
COMMENT ON TABLE report IS
    'Private reader messages: corrections, missing documents, rights of reply and comments. The sender is reader_id (empty on reports sent before 23 Dec 2026); no contact details here.';
COMMENT ON COLUMN report.sender_role_code IS
    'Right of reply only: who the sender says they are. Not proof: staff confirm it before acting.';

-- ------------------------------------------------------------------ report_reply
CREATE TABLE report_reply (
    id uuid NOT NULL DEFAULT pap_uuidv7(),
    created_by uuid NOT NULL DEFAULT pap_current_user_id(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid,
    updated_at timestamptz,
    report_id uuid NOT NULL,
    reply_key uuid NOT NULL,
    body text NOT NULL,
    delivery_code text NOT NULL DEFAULT 'pending',
    attempts integer NOT NULL DEFAULT 0,
    last_attempt_at timestamptz,
    sent_at timestamptz,
    CONSTRAINT report_reply_pkey PRIMARY KEY (id),
    CONSTRAINT report_reply_created_by_fkey FOREIGN KEY (created_by) REFERENCES "user"(id),
    CONSTRAINT report_reply_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES "user"(id),
    CONSTRAINT report_reply_report_id_fkey FOREIGN KEY (report_id) REFERENCES report(id),
    CONSTRAINT report_reply_reply_key_key UNIQUE (reply_key),
    CONSTRAINT report_reply_delivery_code_check CHECK (
        delivery_code IN ('pending', 'sending', 'sent', 'failed', 'no_email')),
    CONSTRAINT report_reply_sent_check CHECK ((delivery_code = 'sent') = (sent_at IS NOT NULL)),
    CONSTRAINT report_reply_attempts_check CHECK (attempts >= 0)
);
COMMENT ON TABLE report_reply IS
    'Private. What staff answered a reader, shown under "My messages" and emailed. reply_key makes a repeated click one reply.';
CREATE INDEX report_reply_report_id_idx ON report_reply (report_id);
CREATE TRIGGER report_reply_audit BEFORE UPDATE ON report_reply
    FOR EACH ROW EXECUTE FUNCTION pap_audit_update();

-- ------------------------------------------------------------------ logins
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'reader_intake') THEN
        CREATE ROLE reader_intake NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO reader_intake;
GRANT SELECT (id, public_id, entity_type_code) ON entity TO reader_intake;
GRANT SELECT (id, service_key) ON "user" TO reader_intake;
GRANT SELECT (entity_id, public_id) ON work_current TO reader_intake;
GRANT SELECT, INSERT, UPDATE ON reader TO reader_intake;
GRANT SELECT, INSERT, UPDATE, DELETE ON reader_challenge TO reader_intake;
GRANT SELECT, INSERT, DELETE ON reader_session TO reader_intake;
GRANT SELECT, INSERT, UPDATE, DELETE ON work_rating TO reader_intake;
GRANT SELECT (id, code, is_on) ON feature_switch TO reader_intake;
GRANT SELECT, INSERT ON report TO reader_intake;
GRANT SELECT (id, report_id, body, created_at) ON report_reply TO reader_intake;

GRANT SELECT (work_id, score, is_counted) ON work_rating TO pap_read;
GRANT SELECT (id, code, is_on) ON feature_switch TO pap_read;

REVOKE ALL ON report FROM report_intake;
REVOKE SELECT (id, service_key) ON "user" FROM report_intake;
REVOKE SELECT (id, public_id) ON entity FROM report_intake;
REVOKE USAGE ON SCHEMA public FROM report_intake;
