-- Rollback 0022: the public API no longer reads a coverage row's period.
REVOKE SELECT (coverage_key) ON coverage_entry FROM pap_read;
