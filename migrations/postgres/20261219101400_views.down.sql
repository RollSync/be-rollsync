-- Removes the views (the full integrity view first: it reads the hourly one).
DROP VIEW IF EXISTS v_integrity_issues_full;
DROP VIEW IF EXISTS v_integrity_issues;
DROP VIEW IF EXISTS v_load_tally;
DROP VIEW IF EXISTS v_stock_level_status;
DROP VIEW IF EXISTS v_stock_by_spec;
DROP VIEW IF EXISTS v_roll_details;
