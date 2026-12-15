-- 0017: read grants for the page endpoints (15 Dec 2026).
--
-- The public API reads as pap_read. The pages added on feat/page-endpoints also read the
-- records the v2 collection loader writes without a *_current projection: affidavits and
-- their lines, government statements, field observations, profile links, the dated
-- district of a local body and alliance membership. Their values are claims (already
-- readable); these grants only let the API find which records belong together.
--
-- coverage_entry is a private working table (RTI requests stay private), so pap_read gets
-- only the public columns: which place, which kind of record, its availability state and
-- when it was last checked. rti_request_id, adapter_key and import_batch_id stay hidden.

GRANT SELECT ON
    affidavit, affidavit_education, affidavit_asset, affidavit_liability, affidavit_case,
    government_claim, field_observation, field_observation_source, person_link,
    local_body_district, front, front_membership
TO pap_read;

GRANT SELECT (id, place_id, dataset_code, coverage_state_code, last_checked_at)
    ON coverage_entry TO pap_read;
