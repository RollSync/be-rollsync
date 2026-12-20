-- Extensions and the small helper functions several tables use: the Indian
-- financial year, the roll-number comparison keys and today's date in India.
--
-- Conventions every RollSync migration follows:
--   * ids are BIGINT identity; humans use roll_no / hold_no / dispatch_no /
--     load_no / count_no / offer_no / list_no.
--   * Business dates are DATE (IST); events are TIMESTAMPTZ (UTC).
--   * Weights in kg, width in mm, length in metres, thickness in micron,
--     money in rupees (NUMERIC, never float).
--   * Status columns are TEXT + CHECK (easy to extend, no enum migrations).
--   * updated_at is set by the app (SQLAlchemy onupdate).
--   * Nothing is hard-deleted: rows are cancelled, closed, retired or
--     deactivated. Foreign keys therefore use the default NO ACTION, so a
--     parent that is still referenced can never disappear. The few
--     ON DELETE CASCADE / SET NULL exist only for the one hard delete the
--     app does: cancelling a mistaken inward (which deletes its rolls).
--   * "Spec" = film + treatment + micron + width_mm. Where a spec is used
--     as a pattern (prices, low-stock levels, count scope), NULL = "any".
--   * Who changed what is written to audit_log by the service layer
--     (AuditService.record) in the same transaction as the change; the
--     database guards the log itself (append-only trigger + grants).

-- Fast "contains" search on roll numbers.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Lets EXCLUDE mix "=" on ids/text with "&&" on date ranges.
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- Indian financial year (April to March) that a date belongs to: 15 Jan 2027 -> 2026.
-- Used by dispatches (invoice numbers restart every year) and offers (OF-2627-...).
CREATE OR REPLACE FUNCTION fin_year(d DATE) RETURNS SMALLINT
LANGUAGE SQL IMMUTABLE PARALLEL SAFE AS $$
    SELECT (extract(year FROM d) - CASE WHEN extract(month FROM d) < 4 THEN 1 ELSE 0 END)::smallint
$$;

-- Short label of that year for document numbers: 15 Jan 2027 -> '2627'.
CREATE OR REPLACE FUNCTION fin_year_code(d DATE) RETURNS TEXT
LANGUAGE SQL IMMUTABLE PARALLEL SAFE AS $$
    SELECT lpad((fin_year(d) % 100)::text, 2, '0') || lpad(((fin_year(d) + 1) % 100)::text, 2, '0')
$$;

-- How we compare our roll numbers and scanned codes: 'S 44756', 's44756 ' -> 'S44756'.
CREATE OR REPLACE FUNCTION roll_code_key(code TEXT) RETURNS TEXT
LANGUAGE SQL IMMUTABLE PARALLEL SAFE AS $$
    SELECT upper(regexp_replace(code, '\s', '', 'g'))
$$;

-- Looser key for matching a supplier's packing list with what we received: also ignores
-- '-', '/' and '.', so 'S-44756' matches 'S 44756'. Used only for matching, never for
-- uniqueness (it could merge two genuinely different roll numbers).
CREATE OR REPLACE FUNCTION roll_match_key(code TEXT) RETURNS TEXT
LANGUAGE SQL IMMUTABLE PARALLEL SAFE AS $$
    SELECT upper(regexp_replace(code, '[\s./-]', '', 'g'))
$$;

-- Today's business date in India (for defaults only).
CREATE OR REPLACE FUNCTION ist_today() RETURNS DATE
LANGUAGE SQL STABLE AS $$
    SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date
$$;
