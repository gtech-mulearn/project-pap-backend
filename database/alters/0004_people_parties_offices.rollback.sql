-- Rollback 0004: drop what 0004_people_parties_offices.sql created (later alters are rolled back first).

DROP TABLE IF EXISTS party_current;
DROP TABLE IF EXISTS office_term_current;
DROP TABLE IF EXISTS person_current;
DROP TABLE IF EXISTS party_position;
DROP TABLE IF EXISTS front_membership;
DROP TABLE IF EXISTS front;
DROP TABLE IF EXISTS party;
DROP TABLE IF EXISTS legislature_term;
DROP TABLE IF EXISTS office_term;
DROP TABLE IF EXISTS post;
DROP TABLE IF EXISTS person_match_input;
DROP TABLE IF EXISTS person_link;
DROP TABLE IF EXISTS person;
