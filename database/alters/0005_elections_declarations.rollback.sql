-- Rollback 0005: drop what 0005_elections_declarations.sql created (later alters are rolled back first).

DROP TABLE IF EXISTS affidavit_current;
DROP TABLE IF EXISTS election_current;
DROP TABLE IF EXISTS affidavit_case;
DROP TABLE IF EXISTS affidavit_liability;
DROP TABLE IF EXISTS affidavit_asset;
DROP TABLE IF EXISTS affidavit_education;
DROP TABLE IF EXISTS affidavit;
DROP TABLE IF EXISTS candidacy;
DROP TABLE IF EXISTS contest;
DROP TABLE IF EXISTS election;
