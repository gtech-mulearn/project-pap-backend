-- Rollback 0027: staff_edit loses every right. The role itself stays, as for the other logins.
-- Before running it, give the staff API another write login, or every staff address fails.
DROP POLICY claim_event_staff_add ON claim_event;
DROP POLICY claim_event_staff_read ON claim_event;
DROP POLICY claim_staff_add ON claim;
DROP POLICY claim_staff_read ON claim;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM staff_edit;
REVOKE USAGE ON SCHEMA public FROM staff_edit;
