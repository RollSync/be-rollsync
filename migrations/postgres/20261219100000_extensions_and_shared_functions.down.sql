-- Removes the shared helper functions and the extensions.
DROP FUNCTION IF EXISTS ist_today();
DROP FUNCTION IF EXISTS roll_match_key(TEXT);
DROP FUNCTION IF EXISTS roll_code_key(TEXT);
DROP FUNCTION IF EXISTS fin_year_code(DATE);
DROP FUNCTION IF EXISTS fin_year(DATE);
DROP EXTENSION IF EXISTS btree_gist;
DROP EXTENSION IF EXISTS pg_trgm;
