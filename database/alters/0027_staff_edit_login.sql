-- 0027: the limited database login of the staff API (/staff/v1/) (backend issue #33).
--
-- The staff API used to write as the database manager (pap_admin), who owns every table. A
-- serious flaw in the API could then drop tables or rewrite the history. staff_edit holds
-- only what the staff API does:
--   * read the tables the console shows;
--   * add records, claims and events. It cannot change or delete a claim, an event, a merge
--     or a sign-in event: that history only grows (rule 7);
--   * change rows only in the tables listed under UPDATE;
--   * delete rows only from the published projections (*_current, which are rebuilt from the
--     claims) and from three link tables.
-- It owns nothing, so it cannot drop or alter a table, switch off a trigger, add a state or
-- a role, or see readers' one-time codes.
-- Loader commands run on the server by the database manager keep using pap_admin.
-- The database manager gives the login its password on hosted databases:
--     ALTER ROLE staff_edit LOGIN PASSWORD '...';
-- A table added later needs its own grant here, in the alter that creates it.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'staff_edit') THEN
        CREATE ROLE staff_edit NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO staff_edit;

-- ------------------------------------------------------------------ read
GRANT SELECT ON
    affidavit, affidavit_asset, affidavit_case, affidavit_current, affidavit_education,
    affidavit_liability, auth_event, boundary, candidacy, claim, claim_event, constituency,
    contest, contribution_event, correction_note, council_decision, council_meeting,
    coverage_entry, data_release, data_release_file, district, election, election_current,
    entity, entity_image, evidence_link, external_id, feature_switch, field_observation,
    field_observation_source, front, front_membership, fund_position, fund_position_current,
    fund_scheme, fund_scheme_current, government_claim, import_batch, import_batch_file,
    import_row, import_sheet, legislature_term, loan, loan_current, local_body,
    local_body_district, local_body_type, manifesto, map_setting, map_upload,
    map_upload_event, map_upload_item, merge_log, merge_queue_item, money_event, office_term,
    office_term_current, organisation, organisation_current, party, party_current,
    party_position, party_role, person, person_current, person_link, person_match_input,
    person_redirect, pin_code_ward, place_current, place_overlap, post, promise,
    promise_current, promise_place, publish_outbox, reader, report, report_reply,
    report_source, roles, rti_reply, rti_request, search_alias, source_current,
    source_page_text, source_record, state, topic, topic_organisation, "user",
    user_credential, user_link_role, user_session, vocabulary_term, ward, work, work_current,
    work_place, work_rating
TO staff_edit;
GRANT SELECT (reader_id) ON reader_session TO staff_edit;  -- to end a blocked reader's sessions

-- ------------------------------------------------------------------ add
GRANT INSERT ON
    affidavit, affidavit_asset, affidavit_case, affidavit_current, affidavit_education,
    affidavit_liability, auth_event, boundary, candidacy, claim, claim_event, constituency,
    contest, correction_note, council_decision, council_meeting, coverage_entry, district,
    election, election_current, entity, entity_image, evidence_link, external_id,
    feature_switch, field_observation, field_observation_source, front, front_membership,
    fund_position, fund_position_current, fund_scheme, fund_scheme_current, government_claim,
    import_batch, import_row, import_sheet, legislature_term, loan, loan_current, local_body,
    local_body_district, manifesto, map_setting, map_upload, map_upload_event,
    map_upload_item, merge_log, merge_queue_item, money_event, office_term,
    office_term_current, organisation, organisation_current, party, party_current,
    party_position, party_role, person, person_current, person_link, person_match_input,
    person_redirect, pin_code_ward, place_current, place_overlap, post, promise,
    promise_current, promise_place, publish_outbox, report_reply, report_source, rti_reply, rti_request,
    source_current, source_record, topic, topic_organisation, "user", user_credential,
    user_link_role, user_session, ward, work, work_current, work_place
TO staff_edit;

-- ------------------------------------------------------------------ change
GRANT UPDATE ON
    affidavit_current, coverage_entry, election_current, external_id, fund_position_current,
    fund_scheme_current, import_batch, import_row, import_sheet, loan_current,
    local_body_type, map_upload_item, merge_queue_item, office_term_current,
    organisation_current, party_current, person_current, place_current, promise_current,
    reader, report, report_reply, rti_request, source_current, topic, "user",
    user_credential, user_link_role, user_session, work_current
TO staff_edit;
GRANT UPDATE (publishable) ON source_record TO staff_edit;
GRANT UPDATE (is_counted) ON work_rating TO staff_edit;
-- Reversing a merge locks its row, and a lock needs UPDATE on one column. The table's own
-- trigger still refuses every change.
GRANT UPDATE (id) ON merge_log TO staff_edit;

-- ------------------------------------------------------------------ delete
GRANT DELETE ON
    affidavit_current, election_current, fund_position_current, fund_scheme_current,
    loan_current, office_term_current, organisation_current, party_current, person_current,
    place_current, promise_current, source_current, work_current,
    person_redirect, reader_session, topic_organisation
TO staff_edit;

-- ------------------------------------------------------------------ row rules
-- claim and claim_event show each login only the rows a policy allows (alter 0016). Staff
-- see and add every claim, link-only sources included.
CREATE POLICY claim_staff_read ON claim FOR SELECT TO staff_edit USING (true);
CREATE POLICY claim_staff_add ON claim FOR INSERT TO staff_edit WITH CHECK (true);
CREATE POLICY claim_event_staff_read ON claim_event FOR SELECT TO staff_edit USING (true);
CREATE POLICY claim_event_staff_add ON claim_event FOR INSERT TO staff_edit WITH CHECK (true);
COMMENT ON POLICY claim_staff_read ON claim IS 'Staff see every claim, link-only sources included.';
COMMENT ON POLICY claim_staff_add ON claim IS 'Staff add claims; no policy lets them change or delete one.';
COMMENT ON POLICY claim_event_staff_read ON claim_event IS 'Staff see the events of every claim.';
COMMENT ON POLICY claim_event_staff_add ON claim_event IS 'Staff add events (Verified); no policy lets them change or delete one.';
