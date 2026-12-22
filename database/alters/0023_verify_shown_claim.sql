-- 0023: a checker verifies the claim that is shown (22 Dec 2026, issue #60).
--
-- The value shown for a field is the claim with the latest valid_from, then the latest in the
-- chain (rule 7). Alter 0016 refused a 'verified' event on any claim that another claim
-- supersedes, but a load could mark the claim shown as superseded by one with an earlier date.
-- Such a value (about 670 on the dev server) stayed on the site and could never be verified.
-- The check now uses the display rule itself. The loaders no longer write such a mark; the
-- claims already written are append-only and stay as they are.

CREATE OR REPLACE FUNCTION pap_check_verify_current() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.event_type_code = 'verified' AND EXISTS (
        SELECT 1 FROM claim c JOIN claim n
            ON n.state_code = c.state_code AND n.entity_id = c.entity_id
           AND n.field_key = c.field_key
           AND (n.valid_from, n.chain_seq) > (c.valid_from, c.chain_seq)
         WHERE c.state_code = NEW.state_code AND c.id = NEW.claim_id
    ) THEN
        RAISE EXCEPTION 'claim % is not the value shown for its field; verify the value shown instead', NEW.claim_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_verify_current() IS 'BEFORE INSERT on claim_event: a verified event is refused on a claim that is not the one shown for its field (the latest valid_from, then the latest in the chain).';
