-- 0011: what the public API's database login (pap_read) may read.
--
-- The API reads with the Django ORM, so it needs the tables themselves (the SQL views that
-- used to hide the private parts are gone). Public projections and identity tables are
-- granted whole. The three tables that also hold private columns are granted COLUMN BY
-- COLUMN, only the columns the API's models select:
--   claim         no extraction user, no draft link, no hash chain;
--   claim_event   no reason text, no check entry, no report link;
--   source_record only the publishable flag (the stored file's key and internal note stay closed).
-- Never granted: report, person_match_input, import and review tables, the ledger's hashes.
-- The login itself is created by the database manager (with a password) on hosted
-- databases; here it is created without login only if missing, so the grants never fail.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pap_read') THEN
        CREATE ROLE pap_read NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO pap_read;

GRANT SELECT ON
    entity, place_overlap, post, legislature_term, contest, candidacy,
    work_place, money_event, manifesto, promise, promise_place, evidence_link,
    place_current, person_current, office_term_current, party_current, election_current,
    affidavit_current, organisation_current, promise_current, fund_scheme_current,
    work_current, fund_position_current, loan_current, source_current, correction_note,
    topic, vocabulary_term, local_body_type
TO pap_read;

GRANT SELECT (id, state_code, entity_id, field_key, value, valid_from, valid_to,
              source_record_id, supersedes_claim_id, supersession_reason, publishable,
              chain_seq, created_at)
    ON claim TO pap_read;

GRANT SELECT (id, state_code, claim_id, event_type_code, created_by, created_at)
    ON claim_event TO pap_read;

GRANT SELECT (id, publishable) ON source_record TO pap_read;

-- Report intake (POST /api/v1/reports) writes through the report_intake service account in
-- the signed-in zone, not through pap_read.
