-- Rollback 0024: the public API no longer reads merged person IDs.
REVOKE SELECT ON person_redirect FROM pap_read;
