-- 0013: one-click verification replaces the blind double check.
--
-- Before: a second person typed the value blind (check_entry, under a review_task), and a
-- 'match' or 'mismatch' event had to point at that entry. Nothing in the code ever wrote
-- these rows.
-- After: a checker sees what the extractor loaded and records one 'verified' event on the
-- claim. A claim has at most one 'verified' event. Who may do it is decided by the role
-- (checker), not by comparing people. Editors never overwrite: a manual edit is a new,
-- superseding claim (claim.supersedes_claim_id), which shows "?" until it is verified.
--
-- Dropped: check_entry, review_task, draft_claim, claim.draft_claim_id and
-- claim_event.check_entry_id with its rule. Role rows are changed in
-- database/seeds/bootstrap.sql (the collector has no login any more).
-- Rollback recreates the structures empty; it cannot bring back rows.

-- Refuse to drop anything that holds data: dropping must never lose a record silently.
DO $$
DECLARE
    n bigint;
BEGIN
    SELECT count(*) INTO n FROM check_entry;
    IF n > 0 THEN
        RAISE EXCEPTION '0013: check_entry has % row(s); resolve them before dropping', n;
    END IF;
    SELECT count(*) INTO n FROM review_task;
    IF n > 0 THEN
        RAISE EXCEPTION '0013: review_task has % row(s); resolve them before dropping', n;
    END IF;
    SELECT count(*) INTO n FROM draft_claim;
    IF n > 0 THEN
        RAISE EXCEPTION '0013: draft_claim has % row(s); resolve them before dropping', n;
    END IF;
    SELECT count(*) INTO n FROM claim WHERE draft_claim_id IS NOT NULL;
    IF n > 0 THEN
        RAISE EXCEPTION '0013: % claim(s) point at a draft_claim; resolve them before dropping', n;
    END IF;
    SELECT count(*) INTO n FROM claim_event WHERE event_type_code IN ('match', 'mismatch');
    IF n > 0 THEN
        RAISE EXCEPTION '0013: % match/mismatch event(s) exist; convert them before dropping', n;
    END IF;
END
$$;

-- claim_event: no check entry any more.
ALTER TABLE claim_event DROP CONSTRAINT claim_event_check1;
ALTER TABLE claim_event DROP CONSTRAINT claim_event_check_entry_id_fkey;
ALTER TABLE claim_event DROP COLUMN check_entry_id;

-- At most one 'verified' event per claim (the partition key state_code must be in the index).
CREATE UNIQUE INDEX claim_event_one_verified_idx ON claim_event (state_code, claim_id)
    WHERE event_type_code = 'verified';
COMMENT ON TABLE claim_event IS 'Append-only. Verification, publication and correction actions on a claim. created_by is the actor. A claim is verified when it has a ''verified'' event, written by a checker.';

-- claim: no draft behind it any more.
DROP INDEX claim_draft_claim_id_idx;
ALTER TABLE claim DROP CONSTRAINT claim_draft_claim_id_fkey;
ALTER TABLE claim DROP COLUMN draft_claim_id;

-- The blind-check tables (their indexes, triggers and the review_task -> report FK go with them).
DROP TABLE check_entry;
DROP TABLE review_task;
DROP TABLE draft_claim;
