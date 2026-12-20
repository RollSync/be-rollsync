-- Removes count results, the open-count guard, count scans, counts and their sequence.
DROP TABLE IF EXISTS stock_count_results;
DROP TRIGGER IF EXISTS count_lines_require_open_count ON stock_count_lines;
DROP FUNCTION IF EXISTS count_lines_require_open_count();
DROP TABLE IF EXISTS stock_count_lines;
DROP TABLE IF EXISTS stock_counts;
DROP SEQUENCE IF EXISTS count_no_seq;
