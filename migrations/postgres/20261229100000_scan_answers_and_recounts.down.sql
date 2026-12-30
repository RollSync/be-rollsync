-- Forgets recount targets, what each count expected and the words of each
-- loading-list scan.
DROP TABLE IF EXISTS stock_count_targets;
ALTER TABLE stock_counts DROP CONSTRAINT IF EXISTS stock_counts_expected_at_close;
ALTER TABLE stock_counts DROP COLUMN IF EXISTS expected_rolls;
ALTER TABLE dispatch_load_scans DROP COLUMN IF EXISTS message;
