-- Views: one place for the joins every screen and export needs, and the
-- integrity checks that must always come back empty.

-- Everything about a roll in one row (master list, roll details, all Excel exports).
CREATE OR REPLACE VIEW v_roll_details AS
SELECT r.id, r.roll_no, r.roll_no_source, r.mill_roll_no, r.film, r.treatment, r.micron, r.width_mm, r.length_m,
       r.mill_weight_kg, r.mill_weight_basis, r.core_weight_kg, r.scale_weight_kg,
       r.scale_weighed_stage, r.scale_weighed_at,
       r.supplier_roll_no, r.location_code, r.remarks,
       r.status, r.version, r.created_at,
       i.inward_no, i.received_on, i.supplier_invoice_no, i.supplier_invoice_date,
       s.name  AS supplier_name,
       h.id    AS hold_id, h.hold_no, hc.name AS hold_customer, h.expires_at AS hold_expires_at,
       d.id    AS dispatch_id, d.dispatch_no, d.invoice_no, d.dispatch_date,
       dc.name AS dispatch_customer, di.dispatched_weight_kg,
       ls.load_id AS active_load_id, l.load_no AS active_load_no
FROM rolls r
JOIN      inwards i              ON i.id = r.inward_id
LEFT JOIN suppliers s            ON s.id = i.supplier_id
LEFT JOIN hold_items hi          ON hi.roll_id = r.id AND hi.released_at IS NULL
LEFT JOIN holds h                ON h.id = hi.hold_id
LEFT JOIN customers hc           ON hc.id = h.customer_id
LEFT JOIN dispatch_items di      ON di.roll_id = r.id AND NOT di.is_cancelled
LEFT JOIN dispatches d           ON d.id = di.dispatch_id
LEFT JOIN customers dc           ON dc.id = d.customer_id
LEFT JOIN dispatch_load_scans ls ON ls.roll_id = r.id AND ls.on_load AND ls.load_active AND ls.removed_at IS NULL
LEFT JOIN dispatch_loads l       ON l.id = ls.load_id;


-- Closing stock: rolls and kg per spec (film + treatment + micron + width), always live.
-- Missing rolls get their own columns and are never part of available stock.
CREATE OR REPLACE VIEW v_stock_by_spec AS
SELECT film, treatment, micron, width_mm,
       count(*)                     FILTER (WHERE status = 'available')    AS available_rolls,
       coalesce(sum(mill_weight_kg) FILTER (WHERE status = 'available'), 0) AS available_kg,
       count(*)                     FILTER (WHERE status = 'on_hold')      AS on_hold_rolls,
       coalesce(sum(mill_weight_kg) FILTER (WHERE status = 'on_hold'), 0)   AS on_hold_kg,
       count(*)                     FILTER (WHERE status = 'missing')      AS missing_rolls,
       coalesce(sum(mill_weight_kg) FILTER (WHERE status = 'missing'), 0)   AS missing_kg
FROM rolls
WHERE status IN ('available', 'on_hold', 'missing')
GROUP BY film, treatment, micron, width_mm;


-- Each active low-stock level against free (available) stock. GET /stock/low and the hourly
-- alert job read this; the job adds low_stock_recover_margin_pct before closing an alert.
-- Available stock is first grouped per spec (a few thousand rows, from rolls_spec_idx), and
-- only then matched with the levels, so 10 lakh rolls are read once, not once per level.
CREATE OR REPLACE VIEW v_stock_level_status AS
WITH free AS (
    SELECT film, treatment, micron, width_mm, count(*) AS rolls, sum(mill_weight_kg) AS kg
    FROM rolls
    WHERE status = 'available'
    GROUP BY film, treatment, micron, width_mm
)
SELECT sl.id AS level_id, sl.film, sl.treatment, sl.micron, sl.width_mm, sl.min_kg, sl.min_rolls,
       coalesce(sum(f.rolls), 0)::BIGINT AS available_rolls,
       coalesce(sum(f.kg), 0)            AS available_kg,
       (sl.min_kg    IS NOT NULL AND coalesce(sum(f.kg), 0) < sl.min_kg)
    OR (sl.min_rolls IS NOT NULL AND coalesce(sum(f.rolls), 0) < sl.min_rolls) AS is_low
FROM stock_levels sl
LEFT JOIN free f
       ON (sl.film      IS NULL OR f.film      = sl.film)
      AND (sl.treatment IS NULL OR f.treatment = sl.treatment)
      AND (sl.micron    IS NULL OR f.micron    = sl.micron)
      AND (sl.width_mm  IS NULL OR f.width_mm  = sl.width_mm)
WHERE sl.is_active
GROUP BY sl.id;


-- Live tally of a loading list (GET /loads/{id}): expected = the hold's open rolls plus the
-- rolls the office added; loaded = rolls on the truck now.
CREATE OR REPLACE VIEW v_load_tally AS
SELECT l.id AS load_id, l.load_no, l.status,
       (SELECT count(*) FROM hold_items hi WHERE hi.hold_id = l.hold_id AND hi.released_at IS NULL)
     + (SELECT count(*) FROM dispatch_load_rolls p WHERE p.load_id = l.id AND p.removed_at IS NULL) AS expected_rolls,
       count(s.id) FILTER (WHERE s.on_load AND s.removed_at IS NULL)                        AS loaded_rolls,
       count(s.id) FILTER (WHERE s.reason = 'swap' AND s.on_load AND s.removed_at IS NULL)  AS swap_rolls,
       count(s.id) FILTER (WHERE s.result = 'red')                                          AS red_scans,
       max(s.scanned_at)                                                                    AS last_scan_at
FROM dispatch_loads l
LEFT JOIN dispatch_load_scans s ON s.load_id = l.id
GROUP BY l.id;


-- Safety net: must always be empty. The hourly job alerts if it is not.
-- The "last movement" check looks only at rolls changed in the last 2 days (a bug shows up
-- when the roll changes), so the hourly run doesn't read 20M movements. The restore drill
-- runs the full version: v_integrity_issues_full.
CREATE OR REPLACE VIEW v_integrity_issues AS
SELECT r.id AS roll_id, r.roll_no, r.status, 'status vs open hold mismatch' AS issue
FROM rolls r
LEFT JOIN hold_items hi ON hi.roll_id = r.id AND hi.released_at IS NULL
WHERE (r.status = 'on_hold') <> (hi.roll_id IS NOT NULL)
UNION ALL
SELECT r.id, r.roll_no, r.status, 'status vs dispatch mismatch'
FROM rolls r
LEFT JOIN dispatch_items di ON di.roll_id = r.id AND NOT di.is_cancelled
WHERE (r.status = 'dispatched') <> (di.roll_id IS NOT NULL)
UNION ALL
SELECT r.id, r.roll_no, r.status, 'status vs last movement mismatch'
FROM rolls r
LEFT JOIN LATERAL (SELECT m.to_status FROM roll_movements m
                   WHERE m.roll_id = r.id ORDER BY m.at DESC, m.id DESC LIMIT 1) m ON TRUE
WHERE r.updated_at >= NOW() - INTERVAL '2 days'
  AND m.to_status IS DISTINCT FROM r.status
UNION ALL
SELECT r.id, r.roll_no, r.status, 'on an active loading list but not sellable'
FROM dispatch_load_scans ls
JOIN rolls r ON r.id = ls.roll_id
WHERE ls.on_load AND ls.load_active AND ls.removed_at IS NULL
  AND r.status NOT IN ('available', 'on_hold')
UNION ALL
SELECT r.id, r.roll_no, r.status, 'unresolved swap but dispatch not marked needs review'
FROM dispatch_swaps sw
JOIN dispatches d ON d.id = sw.dispatch_id
JOIN rolls r      ON r.id = sw.scanned_roll_id
WHERE sw.resolution IS NULL AND NOT d.needs_review AND d.status = 'completed';


-- Every roll, every check (restore drill, or after a suspected bug).
CREATE OR REPLACE VIEW v_integrity_issues_full AS
SELECT * FROM v_integrity_issues WHERE issue <> 'status vs last movement mismatch'
UNION ALL
SELECT r.id, r.roll_no, r.status, 'status vs last movement mismatch'
FROM rolls r
LEFT JOIN roll_status_as_of(NOW()) m ON m.roll_id = r.id
WHERE m.status IS DISTINCT FROM r.status;
