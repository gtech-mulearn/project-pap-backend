-- 0001: extensions every later alter relies on.
-- postgis : boundaries and PIN -> ward lookups (P18)
-- pg_trgm : fuzzy name matching (P6) and trigram search (P12)
-- unaccent: accent-insensitive search for Latin-script names (P12)
-- Creating postgis needs superuser (or a DBA pre-creating it) on managed PostgreSQL.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
