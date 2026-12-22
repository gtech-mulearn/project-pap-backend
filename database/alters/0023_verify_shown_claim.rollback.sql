-- Rollback 0023: refuse a verified event on any superseded claim again (alter 0016).
CREATE OR REPLACE FUNCTION pap_check_verify_current() RETURNS trigger
    LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.event_type_code = 'verified' AND EXISTS (
        SELECT 1 FROM claim s
         WHERE s.state_code = NEW.state_code AND s.supersedes_claim_id = NEW.claim_id
    ) THEN
        RAISE EXCEPTION 'claim % has been superseded; verify the current claim instead', NEW.claim_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION pap_check_verify_current() IS 'BEFORE INSERT on claim_event: a verified event is refused on a superseded claim.';
