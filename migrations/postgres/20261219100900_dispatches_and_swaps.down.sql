-- Removes swaps, dispatch lines, dispatches and the dispatch-number sequence.
DROP TABLE IF EXISTS dispatch_swaps;
DROP TABLE IF EXISTS dispatch_items;
DROP TABLE IF EXISTS dispatches;
DROP SEQUENCE IF EXISTS dispatch_no_seq;
