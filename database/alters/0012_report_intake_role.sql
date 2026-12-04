-- 0012: the database login that stores reader reports (POST /api/v1/reports).
--
-- The public read login (pap_read) must stay read-only, so report intake writes through its
-- own login, report_intake, in the signed-in zone. It may do exactly four things:
--   * read the registry's id and public_id (to check a report's target_id is a real record);
--   * read the id and service_key of the "user" table (to find the intake service account that
--     is recorded as the report's creator);
--   * read reports (to give the next reference number and spot a repeated submission_key);
--   * insert reports.
-- Nothing else: no update, no delete, no other table.
-- The login's password is set by the database manager on hosted databases; here the role is
-- created without login only if missing, so the grants never fail.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'report_intake') THEN
        CREATE ROLE report_intake NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO report_intake;
GRANT SELECT (id, public_id) ON entity TO report_intake;
GRANT SELECT (id, service_key) ON "user" TO report_intake;
GRANT SELECT, INSERT ON report TO report_intake;
