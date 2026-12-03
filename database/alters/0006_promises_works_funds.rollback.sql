-- Rollback 0006: drop what 0006_promises_works_funds.sql created (later alters are rolled back first).

DROP TABLE IF EXISTS loan_current;
DROP TABLE IF EXISTS loan;
DROP TABLE IF EXISTS fund_position_current;
DROP TABLE IF EXISTS fund_position;
DROP TABLE IF EXISTS work_current;
DROP TABLE IF EXISTS money_event;
DROP TABLE IF EXISTS work_place;
DROP TABLE IF EXISTS work;
DROP TABLE IF EXISTS fund_scheme_current;
DROP TABLE IF EXISTS fund_scheme;
DROP TABLE IF EXISTS promise_current;
DROP TABLE IF EXISTS organisation_current;
DROP TABLE IF EXISTS government_claim;
DROP TABLE IF EXISTS evidence_link;
DROP TABLE IF EXISTS promise_place;
DROP TABLE IF EXISTS promise;
DROP TABLE IF EXISTS manifesto;
DROP TABLE IF EXISTS topic_organisation;
DROP TABLE IF EXISTS organisation;
DROP TABLE IF EXISTS topic;
