-- Removes the reconciliation lines, packing list lines, packing lists and their sequence.
DROP TABLE IF EXISTS inward_recon_lines;
DROP TABLE IF EXISTS packing_list_lines;
DROP TABLE IF EXISTS packing_lists;
DROP SEQUENCE IF EXISTS packing_list_no_seq;
