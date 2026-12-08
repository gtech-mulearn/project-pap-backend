-- Rollback of 0012: report_intake loses everything it was granted there.
-- (The role itself stays: it may be a real login on a hosted database.)
REVOKE SELECT, INSERT ON report FROM report_intake;
REVOKE SELECT (id, service_key) ON "user" FROM report_intake;
REVOKE SELECT (id, public_id) ON entity FROM report_intake;
REVOKE USAGE ON SCHEMA public FROM report_intake;
