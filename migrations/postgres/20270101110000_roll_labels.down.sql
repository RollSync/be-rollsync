-- Forgets which label each roll last had printed.
ALTER TABLE rolls DROP CONSTRAINT IF EXISTS rolls_label_printed_together;
ALTER TABLE rolls DROP COLUMN IF EXISTS label_printed_at;
ALTER TABLE rolls DROP COLUMN IF EXISTS label_roll_no;
