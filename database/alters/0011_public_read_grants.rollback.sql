-- Rollback of 0011: pap_read loses access to everything it was granted there.
-- (The role itself stays: it may be a real login on a hosted database.)
REVOKE SELECT ON
    entity, place_overlap, post, legislature_term, contest, candidacy,
    work_place, money_event, manifesto, promise, promise_place, evidence_link,
    place_current, person_current, office_term_current, party_current, election_current,
    affidavit_current, organisation_current, promise_current, fund_scheme_current,
    work_current, fund_position_current, loan_current, source_current, correction_note,
    topic, vocabulary_term, local_body_type
FROM pap_read;

REVOKE SELECT ON claim, claim_event, source_record FROM pap_read;
