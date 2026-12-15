-- Rollback 0017: take back the read grants for the page endpoints.
REVOKE SELECT (id, place_id, dataset_code, coverage_state_code, last_checked_at)
    ON coverage_entry FROM pap_read;

REVOKE SELECT ON
    affidavit, affidavit_education, affidavit_asset, affidavit_liability, affidavit_case,
    government_claim, field_observation, field_observation_source, person_link,
    local_body_district, front, front_membership
FROM pap_read;
