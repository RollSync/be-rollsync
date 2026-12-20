-- Removes rolls, inwards, the own roll-number generator and both sequences.
DROP TABLE IF EXISTS rolls;
DROP TABLE IF EXISTS inwards;
DROP FUNCTION IF EXISTS next_own_roll_no(TEXT);
DROP SEQUENCE IF EXISTS own_roll_no_seq;
DROP SEQUENCE IF EXISTS inward_no_seq;
